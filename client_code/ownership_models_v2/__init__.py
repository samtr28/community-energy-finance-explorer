from ._anvil_designer import ownership_models_v2Template
from anvil import *
import m3.components as m3
import anvil.server
from anvil.js import window
from ..chart_export import download_chart
from ..popup_texts import show_popup       # all popup texts live in popup_texts.py
from ..data_page import DataPageChrome, strip_title, draw_dot_grid
from ..ChartCard import ChartCard
from ..CategoryPopup import CategoryPopup


SURVEY_URL = 'https://redcap.link/comm_energy'
PAGE_NAME  = 'Ownership Explorer'      # used in download file names

# Every chart sits in a ChartCard. Type the chart's name in the card's "chart" property.
# The names come from get_all_ownership_charts (server_code/Ownership_Models.py):
#   ownership_treemap, single_owner_breakdown, multi_owner_semicircles,
#   ownership_tiers_histogram, scale_pies, all_financing_heatmap, objectives_heatmap
#   (also available, not used on the old page: ownership_boxplot)

# Charts whose Plotly title only took space at the top: once the title is hidden,
# the top margin shrinks to this. The others keep their margin (they have toggle
# buttons or column labels up there).
SMALL_TOP_MARGIN = 16
TIGHTEN_TOP = {'single_owner_breakdown', 'ownership_tiers_histogram'}

# Charts whose own title is HIDDEN on screen (empty = every chart shows its title).
# Example: HIDE_TITLE = {'treemap'}
HIDE_TITLE = set()

# Download height for each chart (all downloads are 1100 wide). Charts not listed use
# 650. Make a number bigger if a download looks squashed, smaller if it looks stretched.
EXPORT_HEIGHTS = {
  'ownership_treemap':         650,
  'single_owner_breakdown':    500,
  'multi_owner_semicircles':   600,
  'ownership_tiers_histogram': 550,
  'scale_pies':                440,
  'all_financing_heatmap':     700,
  'objectives_heatmap':        700,
}

# Charts that show their own count ("Out of 25 responses ..."): the download leaves out
# the "Based on 82 of 86 projects" line so the two numbers don't clash
OWN_COUNT_CHARTS = set()

# Charts with dollar amounts: only these say "All amounts in CAD" in the download
MONEY_CHARTS = {'ownership_treemap', 'scale_pies'}

# Treemap download: tiles smaller than this share are listed under the chart, because
# they are too small to carry a label and a picture has no hover
TREEMAP_LIST_BELOW = 0.035

class ownership_models_v2(ownership_models_v2Template):

  # ==================== INITIALISATION ====================

  def __init__(self, **properties):
    self.init_components(**properties)

    self._filters_loaded = False
    self._load_id = 0
    self._titles = {}          # chart key -> Plotly title, used for downloads
    self._project_note = ''    # 'Based on 42 of 86 projects ...', used for downloads
    self._figs = {}            # chart key -> figure, used for downloads
    self._fit_heights = {}     # chart key -> height the chart asked for (layout.meta)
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
    self.layout.ownership_nav.role = 'selected'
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

    all_charts = anvil.server.call('get_all_ownership_charts', **self._get_filter_kwargs())
    if load_id != self._load_id:
      return                       # a newer change started while this one loaded
    self.filters.show_count(all_charts)
    self._project_note = self._make_project_note(all_charts)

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
      self._figs[key] = fig
      # charts that need a set height (heatmaps, donut grid, stake bars) say so in
      # layout.meta['height_px']: the card and the download follow it
      h = _meta_height(fig)
      if h:
        card.plot_height = f'{h}px'
        self._fit_heights[key] = h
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
    show_popup('how_to_om')

  def pilot_btn_click(self, **event_args):
    show_popup('pilot')

  def terms_btn_click(self, **event_args):
    # key terms, with a button that opens the full ownership category definitions
    choice = show_popup('terms_om', extra_buttons=[("Full category definitions", 'categories')])
    if choice == 'categories':
      self.category_button_click()

  def category_button_click(self, **event_args):
    alert(content=CategoryPopup(), title="Ownership Categories",
          dismissible=True, large=True, buttons=[("Close", None)])

  def add_project_click(self, **event_args):
    window.open(SURVEY_URL, '_blank')

  # ==================== DOWNLOADS ====================

  def _download_chart(self, chart_key):
    """Called by each card's Download button (wired in __init__).
    Image title = the card's heading; the chart's own title goes underneath."""
    card = self._cards[chart_key]
    chart_title = self._titles.get(chart_key) or ''
    download_chart(
      plot_component=card.plot,
      chart_key=chart_key,
      active_filters=self._get_active_filters(),
      server_callable='export_chart',          # shared download in Export_Utils
      button=card.download_btn,
      chart_title=card.title or chart_title,
      chart_subtitle=chart_title if card.title else '',
      view=self._view_label(card),
      project_note='' if chart_key in OWN_COUNT_CHARTS else self._project_note,
      page_name=PAGE_NAME,
      # charts with nothing above the plot: almost no top margin once the title is gone
      top_margin=SMALL_TOP_MARGIN if chart_key in TIGHTEN_TOP | {'ownership_treemap'} else None,
      export_height=self._fit_heights.get(chart_key) or EXPORT_HEIGHTS.get(chart_key),
      currency=chart_key in MONEY_CHARTS,
      footnote=self._treemap_note(card) if chart_key == 'ownership_treemap' else None,
    )

  def _treemap_note(self, card):
    """'Not labelled: Other grants 2% · Lending-based 1% ...' for the treemap download.
    Uses the shares the chart already shows (no survey rows)."""
    try:
      fig = self._figs.get('ownership_treemap')
      trace = fig.data[card.selected_view if len(fig.data) > 1 else 0]
      parents, values = list(trace.parents), list(trace.values)
      labels = [str(l).replace('<br>', ' ') for l in trace.labels]
      nested = any(parents)           # categories with tiles inside, or one flat level
      total = sum(v for p, v in zip(parents, values) if not p)
      if not total:
        return ''
      small = []
      for label, p, v in zip(labels, parents, values):
        share = v / total
        is_tile = bool(p) if nested else True
        if is_tile and label and share < TREEMAP_LIST_BELOW:
          small.append((share, f'{label} {share:.0%}' if share >= 0.005 else f'{label} <1%'))
      small.sort(key=lambda x: -x[0])
      if not small:
        return ''
      return 'Smaller items: ' + '  ·  '.join(t for _, t in small)
    except Exception as e:
      print(f"Treemap note skipped: {e}")
      return ''

  def _view_label(self, card):
    """Name of the view showing on a card with view buttons, else ''."""
    labels = [v.strip() for v in (card.views or '').split(',') if v.strip()]
    if len(labels) > 1 and 0 <= card.selected_view < len(labels):
      return labels[card.selected_view]
    return ''

  def _make_project_note(self, charts):
    """Line for the download image, from the same counts as the line under the filters."""
    if charts.get('no_results'):
      return ''
    n, total = charts.get('project_count'), charts.get('total_projects')
    if n is None:
      return ''
    noun = 'project' if n == 1 else 'projects'
    if total and not charts.get('anon_excluded'):
      return f'Based on {n} of {total} projects in the pilot dataset'
    return f'Based on {n} {noun} in the pilot dataset'


def _meta_height(fig):
  """The height (px) a server chart asked for in layout.meta['height_px'], or None."""
  try:
    meta = fig.layout.meta
    if meta is None:
      return None
    h = meta['height_px'] if isinstance(meta, dict) else getattr(meta, 'height_px', None)
    return int(h) if h else None
  except Exception:
    return None