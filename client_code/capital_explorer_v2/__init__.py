from ._anvil_designer import capital_explorer_v2Template
from anvil import *
import m3.components as m3
import anvil.server
from anvil.js import window
from ..chart_export import download_chart
from ..InfoPopupCE import InfoPopupCE
from ..data_page import DataPageChrome, strip_title, draw_dot_grid
from ..ChartCard import ChartCard


SURVEY_URL = 'https://redcap.link/comm_energy'

# Every chart sits in a ChartCard. Type the chart's name in the card's "chart" property.
# The names come from get_all_capital_charts (server_code/Cap_Explorer.py):
#   sankey, treemap, scale_pies, stacked_bar, time_chart, box_plot,
#   bottleneck_chart, alt_financing_bar

# Charts whose Plotly title only took space at the top: once the title is hidden,
# the top margin shrinks to this. The others keep their margin (they have toggle
# buttons or column labels up there).
SMALL_TOP_MARGIN = 16
TIGHTEN_TOP = {'stacked_bar', 'time_chart', 'box_plot', 'bottleneck_chart', 'alt_financing_bar'}

# Charts whose own title is HIDDEN on screen (empty = every chart shows its title).
# Example: HIDE_TITLE = {'treemap'}
HIDE_TITLE = set()

class capital_explorer_v2(capital_explorer_v2Template):

  # ==================== INITIALISATION ====================

  def __init__(self, **properties):
    self.init_components(**properties)

    self._filters_loaded = False
    self._load_id = 0
    self._titles = {}          # chart key -> Plotly title, used for downloads
    self._dots_drawn = False

    # FilterBar component (designer name: filter_bar); same filters, new look
    self.filters = self.filter_bar.setup(
      on_apply=self.apply_filters,
      defaults={'project_scale': [
        "Micro (< $100K)", "Small ($100K-$1M)", "Medium ($1M-$5M)",
        "Large ($5M-$25M)", "Very Large ($25M-$100M)"
      ]},
    )

    self.chrome = DataPageChrome(self.header_card, self.header_bar, self.sticky_bar)
    # DataPageBar component (designer name: sticky_bar): Filters · N + the info buttons
    self.sticky_bar.connect(self.filter_bar)
    self.sticky_bar.set_event_handler('x-how-click',   self.info_btn_click)
    self.sticky_bar.set_event_handler('x-pilot-click', self.pilot_btn_click)
    self.sticky_bar.set_event_handler('x-terms-click', self.terms_btn_click)
    self._cards = self._find_cards()

    # Read more and Download for every card are wired here, nothing to set in the designer
    for key, card in self._cards.items():
      card.set_event_handler('download_click', lambda k=key, **e: self._download_chart(k))
      if card.read_more_lines:
        self.chrome.add_read_more(card.description_text, card.more_link, card.read_more_lines)
      if card.note_lines:
        self.chrome.add_read_more(card.note_text, card.note_more_link, card.note_lines)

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

  # ==================== CHART CARDS ====================

  def _find_cards(self):
    """Every ChartCard on the page, by its 'chart' property (set in the designer)."""
    found = []

    # 1) every component the designer gave a name (they're attributes of the form)
    for name in dir(self):
      if name.startswith('_'):
        continue
      try:
        comp = getattr(self, name)
      except Exception:
        continue
      if isinstance(comp, ChartCard):
        found.append(comp)

    # 2) anything inside page_content, in case a card is nested somewhere unusual
    def walk(container):
      for comp in container.get_components():
        if isinstance(comp, ChartCard):
          found.append(comp)
        elif hasattr(comp, 'get_components'):
          walk(comp)
    start = getattr(self, 'page_content', None)
    if start is not None and hasattr(start, 'get_components'):
      walk(start)

    cards = {}
    for card in found:
      if card.chart:
        cards[card.chart] = card
    return cards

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

    for name in self._cards:
      if name not in all_charts:
        print(f"ChartCard: no chart called '{name}'. Check the card's chart property (spelling).")

    for key, card in self._cards.items():
      fig = all_charts.get(key)
      if fig is None:
        continue
      if key in HIDE_TITLE:
        margin = SMALL_TOP_MARGIN if key in TIGHTEN_TOP else None
        self._titles[key] = strip_title(fig, margin_top=margin)
      else:
        try:
          self._titles[key] = fig.layout.title.text or ''   # used for the download banner
        except Exception:
          self._titles[key] = ''
      card.figure = fig            # the card keeps the view the reader picked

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

  # ==================== DOWNLOADS ====================

  def _download_chart(self, chart_key):
    """Called by each card's Download button (wired in __init__)."""
    card = self._cards[chart_key]
    download_chart(
      plot_component=card.plot,
      chart_key=chart_key,
      active_filters=self._get_active_filters(),
      server_callable='export_capital_chart',
      button=card.download_btn,
      chart_title=self._titles.get(chart_key),
    )