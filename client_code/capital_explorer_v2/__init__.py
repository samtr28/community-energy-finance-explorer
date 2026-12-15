from ._anvil_designer import capital_explorer_v2Template
from anvil import *
import m3.components as m3
import anvil.server
from anvil.js import window
from ..chart_export import download_chart
from ..InfoPopupCE import InfoPopupCE
from ..filter_bar import build_filter_bar
from ..data_page import DataPageChrome, strip_title, draw_dot_grid


SURVEY_URL = 'https://redcap.link/comm_energy'

# chart key (from get_all_capital_charts) -> Plot component name
PLOTS = {
  'sankey':            'capital_flow_plot',
  'treemap':           'bubble_plot',
  'scale_pies':        'scale_pies_plot',
  'stacked_bar':       'stacked_plot',
  'time_chart':        'funding_time_plot',
  'box_plot':          'box_plot',
  'bottleneck_chart':  'lollipop_chart',
  'alt_financing_bar': 'alt_financing_bar_plot',
}

# Charts whose Plotly title only took space at the top: once the title is hidden,
# the top margin shrinks to this. The others keep their margin (they have toggle
# buttons or column labels up there).
SMALL_TOP_MARGIN = 16
TIGHTEN_TOP = {'stacked_bar', 'time_chart', 'box_plot', 'bottleneck_chart', 'alt_financing_bar'}

# Charts whose own title is HIDDEN on screen (empty = every chart shows its title).
# Example: HIDE_TITLE = {'treemap'}
HIDE_TITLE = set()

# (text component, Read more link, lines shown before "Read more")
# Any pair you haven't added in the designer yet is skipped.
READ_MORE = [
  ('sankey_text',        'sankey_more_link',   15),
  ('rich_text_3',        'treemap_more_link',  3),
  ('text_2',             'pies_more_link',     3),
  ('text_10',            'pies_note_more_link', 2),
  ('text_6',             'stacked_more_link',  3),
  ('text_1_copy_copy',   'box_more_link',      3),
  ('text_1',             'bottleneck_more_link', 3),
  ('text_1_copy_copy_2', 'alt_more_link',      3),
]


class capital_explorer_v2(capital_explorer_v2Template):

  # ==================== INITIALISATION ====================

  def __init__(self, **properties):
    self.init_components(**properties)

    self._filters_loaded = False
    self._load_id = 0
    self._titles = {}          # chart key -> Plotly title, used for downloads
    self._dots_drawn = False

    self.filters = build_filter_bar(
      self.filter_bar,
      on_apply=self.apply_filters,
      defaults={'project_scale': [
        "Micro (< $100K)", "Small ($100K-$1M)", "Medium ($1M-$5M)",
        "Large ($5M-$25M)", "Very Large ($25M-$100M)"
      ]},
    )

    self.chrome = DataPageChrome(self.header_card, self.header_bar, self.sticky_bar)
    for text_name, link_name, lines in READ_MORE:
      self.chrome.add_read_more(getattr(self, text_name, None),
                                getattr(self, link_name, None), lines)

  def form_show(self, **event_args):
    """Load data once on first show, highlight the nav link, start the header bar."""
    self.layout.reset_links()
    self.layout.capital_nav.role = 'selected'
    self.chrome.attach()

    if not self._filters_loaded:
      self._filters_loaded = True
      self.apply_filters()

  def form_hide(self, **event_args):
    """Bind to the form's 'hide' event in the designer."""
    self.chrome.detach()

  # ==================== FILTERS ====================

  def _get_filter_kwargs(self):
    return self.filters.get_kwargs()

  def _get_active_filters(self):
    """Human-readable filter labels for export annotations."""
    return self.filters.get_active_labels()

  # ==================== CHART LOADING ====================

  def apply_filters(self):
    """Single server call that reloads all charts for the current filters."""
    self._load_id += 1
    load_id = self._load_id

    self.filters.refresh_ui()
    self.filters.show_loading()

    all_charts = anvil.server.call('get_all_capital_charts', **self._get_filter_kwargs())
    if load_id != self._load_id:
      return                       # a newer change started while this one loaded
    self.filters.show_count(all_charts)

    for key, plot_name in PLOTS.items():
      fig = all_charts.get(key)
      plot = getattr(self, plot_name, None)
      if fig is None or plot is None:
        continue
      if key in HIDE_TITLE:
        margin = SMALL_TOP_MARGIN if key in TIGHTEN_TOP else None
        self._titles[key] = strip_title(fig, margin_top=margin)
      else:
        try:
          self._titles[key] = fig.layout.title.text or ''   # used for the download banner
        except Exception:
          self._titles[key] = ''
      plot.figure = fig

    self._draw_add_card(all_charts.get('total_projects'))
    self.chrome.refresh()

  def _draw_add_card(self, total):
    """'86 projects in the pilot dataset' + the dots. The total doesn't change with filters."""
    if self._dots_drawn or not total:
      return
    self._dots_drawn = True
    if hasattr(self, 'add_number'):
      self.add_number.text = f"{total}"
    if hasattr(self, 'dot_grid'):
      draw_dot_grid(self.dot_grid, total)

  # ==================== HEADER BUTTONS ====================
  # The full header and the compact bar use the same three handlers.

  def info_btn_click(self, **event_args):
    alert(
      content=InfoPopupCE(),
      title="How to use this page",
      large=True,
      buttons=[("Close", None)],
    )

  def pilot_btn_click(self, **event_args):
    self._popup("Pilot dataset notice", self.pilot_notice_text)

  def terms_btn_click(self, **event_args):
    self._popup("Key terms used on this page", self.key_terms_text)

  def _popup(self, title, component):
    """Show a text component kept in the hidden 'parked' panel in a popup."""
    try:
      component.remove_from_parent()
    except Exception:
      pass
    component.visible = True
    alert(content=component, title=title, large=True, buttons=[("Close", None)])

  def add_project_click(self, **event_args):
    window.open(SURVEY_URL, '_blank')

  # ==================== CHART DOWNLOAD ====================

  def _download_chart(self, chart_key, button=None):
    download_chart(
      plot_component=getattr(self, PLOTS[chart_key]),
      chart_key=chart_key,
      active_filters=self._get_active_filters(),
      server_callable='export_capital_chart',
      button=button,
      chart_title=self._titles.get(chart_key),
    )

  # One handler per Download button; wire each in the designer
  def download_sankey_btn_click(self, **event_args):
    self._download_chart('sankey', button=self.download_sankey_btn)

  def download_treemap_btn_click(self, **event_args):
    self._download_chart('treemap', button=self.download_treemap_btn)

  def download_pies_btn_click(self, **event_args):
    self._download_chart('scale_pies', button=self.download_pies_btn)

  def download_stacked_btn_click(self, **event_args):
    self._download_chart('stacked_bar', button=self.download_stacked_btn)

  def download_time_btn_click(self, **event_args):
    self._download_chart('time_chart', button=self.download_time_btn)

  def download_box_btn_click(self, **event_args):
    self._download_chart('box_plot', button=self.download_box_btn)

  def download_bottleneck_btn_click(self, **event_args):
    self._download_chart('bottleneck_chart', button=self.download_bottleneck_btn)

  def download_alt_btn_click(self, **event_args):
    self._download_chart('alt_financing_bar', button=self.download_alt_btn)