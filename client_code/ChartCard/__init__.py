from ._anvil_designer import ChartCardTemplate
from anvil import *
import plotly.graph_objects as go
import anvil.server
import m3.components as m3
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables
import anvil


class ChartCard(ChartCardTemplate):
  """
  Reusable chart card for the data pages (role v2-data-card).

  Set in the designer (Properties panel when the card is on a page):
    chart              which chart this card shows, typed in (e.g. sankey). The names each
                       page uses are listed at the top of that page's code.
    title              heading above the description
    description        the description text (paste it unchanged)
    description_format markdown (plain text with blank lines) or restricted_html (text with <p>, <strong>)
    read_more_lines    lines shown before "Read more" (0 = always show all)
    note               optional small note under the chart
    note_lines         lines of the note shown before "Read more" (0 = show all)
    edge_colour        colour of the top edge (empty = teal)
    plot_height        chart height, e.g. 55vh
    layout             side (text left, chart right) or stacked (text on top, chart below)
    views              view button labels, separated by commas, e.g. By Project Count, By Dollar Amount
    view_colour        colour of the selected view button (empty = Navy)
    show_download      show the Download button
    card_background    card background (empty = white)
    title_colour       heading colour        (empty = as designed inside ChartCard)
    text_colour        description colour    (empty = as designed)
    link_colour        Read more colour      (empty = as designed)
    download_colour    Download text + icon  (empty = as designed)
    note_colour        note colour           (empty = as designed)
    note_background    note box colour       (empty = as designed)

  Used from the page's code:
    card.figure = fig          draws the chart (keeps the view the reader picked)
    card.plot                  the Plot component (for downloads)
    card.selected_view         0, 1, ... the view now showing
  Events:
    download_click             the Download button was clicked
    view_change(index, label)  a view button was clicked

  View buttons switch the chart by themselves when either
    - the figure has one trace per view (trace 0 = first view, trace 1 = second ...), or
    - each trace has meta={'view': n} set on the server.
  """

  def __init__(self, **properties):
    # defaults (the designer's values replace these)
    self.chart = ''
    self._title = ''
    self._description = ''
    self._description_format = 'markdown'
    self._read_more_lines = 3
    self._note = ''
    self._note_lines = 0
    self._edge_colour = ''
    self._plot_height = '55vh'
    self._layout = 'side'
    self._views = ''
    self._view_colour = ''
    self._show_download = True
    self._colours = {'card_background': '', 'title_colour': '', 'text_colour': '',
                     'link_colour': '', 'download_colour': '', 'note_colour': '',
                     'note_background': ''}
    self._designed = None          # colours as set inside ChartCard, used when a property is empty
    self.selected_view = 0
    self._view_buttons = []
    self._ready = False

    self.init_components(**properties)

    self._ready = True
    self._designed = {
      'card_background': self.background,
      'title_colour':    self.title_heading.text_color,
      'text_colour':     self.description_text.foreground,
      'link_colour':     self.more_link.text_color,
      'download_colour': self.download_btn.text_color,
      'note_colour':     self.note_text.foreground,
      'note_background': self._note_box().background_color if self._note_box() else '',
    }
    self._update_all()

  # ==================== PROPERTIES ====================

  @property
  def title(self): return self._title
  @title.setter
  def title(self, value):
    self._title = value or ''
    self._update_text()

  @property
  def description(self): return self._description
  @description.setter
  def description(self, value):
    self._description = value or ''
    self._update_text()

  @property
  def description_format(self): return self._description_format
  @description_format.setter
  def description_format(self, value):
    self._description_format = value or 'markdown'
    self._update_text()

  @property
  def read_more_lines(self): return self._read_more_lines
  @read_more_lines.setter
  def read_more_lines(self, value):
    self._read_more_lines = int(value or 0)
    self._update_text()

  @property
  def note(self): return self._note
  @note.setter
  def note(self, value):
    self._note = value or ''
    self._update_text()

  @property
  def note_lines(self): return self._note_lines
  @note_lines.setter
  def note_lines(self, value):
    self._note_lines = int(value or 0)
    self._update_text()

  @property
  def edge_colour(self): return self._edge_colour
  @edge_colour.setter
  def edge_colour(self, value):
    self._edge_colour = value or ''
    self._update_look()

  @property
  def plot_height(self): return self._plot_height
  @plot_height.setter
  def plot_height(self, value):
    self._plot_height = value or '55vh'
    self._update_look()

  @property
  def layout(self): return self._layout
  @layout.setter
  def layout(self, value):
    self._layout = value or 'side'
    self._update_look()

  @property
  def views(self): return self._views
  @views.setter
  def views(self, value):
    self._views = value or ''
    self._build_views()

  @property
  def view_colour(self): return self._view_colour
  @view_colour.setter
  def view_colour(self, value):
    self._view_colour = value or ''
    self._style_views()

  @property
  def show_download(self): return self._show_download
  @show_download.setter
  def show_download(self, value):
    self._show_download = bool(value)
    self._update_look()

  @property
  def card_background(self): return self._colours['card_background']
  @card_background.setter
  def card_background(self, value):
    self._colours['card_background'] = value or ''
    self._update_colours()

  @property
  def title_colour(self): return self._colours['title_colour']
  @title_colour.setter
  def title_colour(self, value):
    self._colours['title_colour'] = value or ''
    self._update_colours()

  @property
  def text_colour(self): return self._colours['text_colour']
  @text_colour.setter
  def text_colour(self, value):
    self._colours['text_colour'] = value or ''
    self._update_colours()

  @property
  def link_colour(self): return self._colours['link_colour']
  @link_colour.setter
  def link_colour(self, value):
    self._colours['link_colour'] = value or ''
    self._update_colours()

  @property
  def download_colour(self): return self._colours['download_colour']
  @download_colour.setter
  def download_colour(self, value):
    self._colours['download_colour'] = value or ''
    self._update_colours()

  @property
  def note_colour(self): return self._colours['note_colour']
  @note_colour.setter
  def note_colour(self, value):
    self._colours['note_colour'] = value or ''
    self._update_colours()

  @property
  def note_background(self): return self._colours['note_background']
  @note_background.setter
  def note_background(self, value):
    self._colours['note_background'] = value or ''
    self._update_colours()

  @property
  def figure(self):
    return self.plot.figure
  @figure.setter
  def figure(self, fig):
    self._apply_view(fig)
    self.plot.figure = fig

  # the parts the page needs for Read more
  @property
  def description_component(self): return self.description_text
  @property
  def note_component(self): return self.note_text

  # ==================== DRAWING ====================

  def _update_all(self):
    self._update_text()
    self._update_look()
    self._update_colours()
    self._build_views()

  def _update_text(self):
    if not self._ready:
      return
    self.title_heading.text = self._title
    self.title_heading.visible = bool(self._title)

    self.description_text.format = self._description_format
    self.description_text.content = self._description
    self.description_text.visible = bool(self._description)
    self.more_link.visible = bool(self._description) and self._read_more_lines > 0

    self.note_text.format = self._description_format
    self.note_text.content = self._note
    self.note_text.visible = bool(self._note)
    self.note_more_link.visible = bool(self._note) and self._note_lines > 0
    if self._note_box():
      self._note_box().visible = bool(self._note)      # no note = no empty box

  def _update_look(self):
    if not self._ready:
      return
    colour = _css_colour(self._edge_colour)
    self.border = f'5px solid {colour}' if colour else ''
    self.role = ['v2-data-card', 'v2-data-card-stacked'] if self._layout == 'stacked' else 'v2-data-card'
    self.plot.height = self._plot_height
    self.download_btn.visible = self._show_download

  def _update_colours(self):
    """Each colour property wins when set; empty = the colour designed inside ChartCard."""
    if not self._ready or self._designed is None:
      return
    pick = lambda key: self._colours[key] or self._designed[key]
    self.background                 = pick('card_background')
    self.title_heading.text_color   = pick('title_colour')
    self.description_text.foreground = pick('text_colour')
    self.more_link.text_color       = pick('link_colour')
    self.note_more_link.text_color  = pick('link_colour')
    self.download_btn.text_color    = pick('download_colour')
    self.download_btn.icon_color    = pick('download_colour')
    self.note_text.foreground       = pick('note_colour')
    if self._note_box():
      self._note_box().background_color = pick('note_background')

  def _note_box(self):
    """The optional M3 Card around the note (named note_box in the designer)."""
    return getattr(self, 'note_box', None)

  # ==================== VIEW BUTTONS ====================

  def _labels(self):
    return [v.strip() for v in (self._views or '').split(',') if v.strip()]

  def _build_views(self):
    if not self._ready:
      return
    self.views_panel.clear()
    self._view_buttons = []
    labels = self._labels()
    self.views_panel.visible = len(labels) > 1
    if self.selected_view >= len(labels):
      self.selected_view = 0
    for i, label in enumerate(labels):
      btn = m3.Button(text=label, appearance='outlined', font_size=14)
      btn.set_event_handler('click', lambda i=i, **e: self._view_clicked(i))
      self.views_panel.add_component(btn)
      self._view_buttons.append(btn)
    self._style_views()

  def _style_views(self):
    colour = self._view_colour or 'theme:Navy'
    for i, btn in enumerate(self._view_buttons):
      on = (i == self.selected_view)
      btn.appearance       = 'filled' if on else 'outlined'
      btn.background_color = colour if on else ''
      btn.text_color       = 'theme:White' if on else colour

  def _view_clicked(self, index):
    self.selected_view = index
    self._style_views()
    fig = self.plot.figure
    if fig is not None:
      self._apply_view(fig)
      self.plot.figure = fig
      try:
        self.plot.redraw()
      except Exception:
        pass
    labels = self._labels()
    self.raise_event('view_change', index=index, label=labels[index] if index < len(labels) else '')

  def _apply_view(self, fig):
    """Show only the traces that belong to the selected view."""
    n = len(self._labels())
    if fig is None or n < 2:
      return
    try:
      traces = list(fig.data)
      for i, t in enumerate(traces):
        view = None
        try:
          meta = t.meta
          if isinstance(meta, dict) and 'view' in meta:
            view = int(meta['view'])
        except Exception:
          pass
        if view is None and len(traces) == n:
          view = i
        if view is not None:
          t.visible = (view == self.selected_view)
    except Exception as e:
      print(f"Chart view switch skipped: {e}")

  # ==================== EVENTS ====================

  def download_btn_click(self, **event_args):
    self.raise_event('download_click')


def _css_colour(value):
  """'theme:Navy' -> the theme's hex value; '#182C56' stays as it is."""
  if not value:
    return ''
  if str(value).startswith('theme:'):
    try:
      return anvil.app.theme_colors[value[6:]]
    except Exception:
      return ''
  return value