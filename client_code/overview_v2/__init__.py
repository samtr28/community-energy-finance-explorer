from ._anvil_designer import overview_v2Template
from anvil import *
import m3.components as m3
import plotly.graph_objects as go
import anvil.server
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables
from ..chart_export import download_chart

PAGE_NAME = 'Overview'          # used in download file names


class overview_v2(overview_v2Template):
  # ==================== INITIALISATION ====================

  def __init__(self, **properties):
    self.init_components(**properties)
    self._data_loaded = False
    self._project_num = None

    # Map card (ChartCard, designer name map_chart_card, chart property: province_map).
    # Until it's on the page, the old Plot (province_map) keeps working.
    self._map_card = getattr(self, 'map_chart_card', None)
    if self._map_card is not None:
      self._map_card.set_event_handler('download_click',
                                       lambda **e: self._download_chart('province_map'))
      try:
        self._map_card.plot.interactive = False    # the map is a picture: no zoom or drag
      except Exception:
        pass

  def form_show(self, **event_args):
    """Load data once on first show, and highlight the nav link."""
    self.layout.reset_links()
    self.layout.overview_nav.role = 'selected'

    if not self._data_loaded:
      self._data_loaded = True
      self.load_data()


  # ==================== DATA LOADING ====================

  def load_data(self):
    """Single server call to populate all summary stats and charts."""
    data = anvil.server.call('get_all_overview_data')

    # ── Summary stats ──
    summary = data['summary']
    self._project_num = summary['project_num']
    self.project_number.text       = f"{summary['project_num']}"
    self.total_funding_number.text = f"${summary['total_cost'] / 1e9:.1f}B"

    # ── Charts ──
    if self._map_card is not None:
      self._map_card.figure = data['province_map']
    elif hasattr(self, 'province_map'):
      self.province_map.figure = data['province_map']       # old map, before the ChartCard


  # ==================== NAVIGATION ====================

  def owner_btn_click(self, **event_args):
    open_form('ownership_models')

  def outcome_btn_click(self, **event_args):
    open_form('outcomes_impacts')

  def cap_btn_click(self, **event_args):
    open_form('capital_explorer')

  def proj_btn_click(self, **event_args):
    open_form('projects_explorer')

  # ==================== CHART DOWNLOAD ====================

  def _download_chart(self, chart_key):
    """Download a chart card's chart as a decorated image."""
    card = {'province_map': self._map_card}[chart_key]
    n = self._project_num
    download_chart(
      plot_component=card.plot,
      chart_key=chart_key,
      active_filters={},                       # Overview has no filters
      server_callable='export_chart',          # shared callable in Export_Utils
      button=card.download_btn,
      chart_title=card.title,
      project_note=f'Based on {n} projects in the pilot dataset' if n else '',
      page_name=PAGE_NAME,
      currency=False,
      export_height=650,
    )