from ._anvil_designer import ChartCardTemplate
from anvil import *
import plotly.graph_objects as go
import anvil.server
import m3.components as m3
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables
import anvil
from anvil.js import get_dom_node, window
try:
  from anvil.designer import in_designer
except Exception:
  in_designer = False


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
    text_width         side layout only: width of the text column in % (e.g. 33)
    views              view button labels, separated by commas, e.g. By Project Count, By Dollar Amount
    view_colour        background of the selected view button (empty = Navy)
    view_text_colour   text of the view buttons (empty = White on the selected button,
                       view_colour on the others). Set it for a light view_colour,
                       e.g. view_colour Navy Lightest 2 + view_text_colour Navy.
    show_download      show the Download button
    phone_scroll       on phones, keep the chart 720px wide and scroll sideways (for wide
                       charts like the Sankey); off = the chart shrinks to the phone's width
    card_background    card background (empty = white)
    title_colour       heading colour        (empty = as designed inside ChartCard)
    text_colour        description colour    (empty = as designed)
    link_colour        Read more colour      (empty = as designed)
    download_colour    Download text + icon  (empty = as designed)
    note_colour        note colour           (empty = as designed)
    note_background    note box colour       (empty = as designed)

  Optional link card at the bottom of the card (a LinkCard named footer_link inside
  ChartCard):
    show_footer          show the link card (off = hidden, whatever else is filled in)
    footer_title         its title (e.g. Project explorer)
    footer_description   its description
    footer_icon          its icon (e.g. mi:map)
    footer_url           web address to open in a new tab; empty = the footer_click event
    footer_background, footer_title_colour, footer_icon_colour, footer_text_colour,
    footer_edge_colour, footer_circle_colour,
    footer_arrow_colour  its colours (empty = LinkCard's defaults)
    footer_background_opacity  how strong footer_background is, 0-100 % (empty or 100 = solid)
  Event:
    footer_click         the footer link was clicked (when footer_url is empty)

  Used from the page's code:
    card.figure = fig          draws the chart (keeps the view the reader picked)
    card.plot                  the Plot component (for downloads)
    card.selected_view         0, 1, ... the view now showing
  Events:
    download_click             the Download button was clicked
    x-view-change(index, label) a view button was clicked (nothing needs to listen;
                               the card switches the chart itself)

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
    self._text_width = 33
    self._note_moved = False
    self._views = ''
    self._view_colour = ''
    self._view_text_colour = ''
    self._show_download = True
    self._phone_scroll = False
    self._colours = {'card_background': '', 'title_colour': '', 'text_colour': '',
                     'link_colour': '', 'download_colour': '', 'note_colour': '',
                     'note_background': ''}
    self._show_footer = False
    self._footer_opacity = 100
    self._footer = {'footer_title': '', 'footer_description': '', 'footer_icon': '',
                    'footer_url': '', 'footer_background': '', 'footer_title_colour': '',
                    'footer_icon_colour': '', 'footer_text_colour': '', 'footer_edge_colour': '',
                    'footer_circle_colour': '', 'footer_arrow_colour': ''}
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
    footer = getattr(self, 'footer_link', None)
    if footer is not None:
      footer.set_event_handler('click', lambda **e: self.raise_event('footer_click'))
    self._update_all()

  # ==================== PROPERTIES ====================

  def _footer_prop(name):
    return property(lambda self: self._footer[name],
                    lambda self, v: (self._footer.__setitem__(name, v or ''), self._update_footer()))
  footer_title         = _footer_prop('footer_title')
  footer_description   = _footer_prop('footer_description')
  footer_icon          = _footer_prop('footer_icon')
  footer_url           = _footer_prop('footer_url')
  footer_background    = _footer_prop('footer_background')
  footer_title_colour  = _footer_prop('footer_title_colour')
  footer_icon_colour   = _footer_prop('footer_icon_colour')
  footer_text_colour   = _footer_prop('footer_text_colour')
  footer_edge_colour   = _footer_prop('footer_edge_colour')
  footer_circle_colour = _footer_prop('footer_circle_colour')
  footer_arrow_colour  = _footer_prop('footer_arrow_colour')
  del _footer_prop

  @property
  def footer_background_opacity(self): return self._footer_opacity
  @footer_background_opacity.setter
  def footer_background_opacity(self, value):
    self._footer_opacity = value
    self._update_footer()

  @property
  def show_footer(self): return self._show_footer
  @show_footer.setter
  def show_footer(self, value):
    self._show_footer = bool(value)
    self._update_footer()

  def _update_footer(self):
    """Show the link card at the bottom when show_footer is on, and pass its settings on."""
    if not self._ready:
      return
    footer = getattr(self, 'footer_link', None)
    if footer is None:
      return
    try:
      f = self._footer
      footer.visible = self._show_footer
      if not self._show_footer:
        return
      footer.title = f['footer_title']
      footer.description = f['footer_description']
      footer.icon = f['footer_icon'] or 'mi:arrow_forward'
      footer.url = f['footer_url']
      footer.card_background = f['footer_background']
      footer.background_opacity = self._footer_opacity if self._footer_opacity not in (None, '') else 100
      footer.title_colour = f['footer_title_colour']
      footer.icon_colour = f['footer_icon_colour']
      footer.text_colour = f['footer_text_colour']
      footer.edge_colour = f['footer_edge_colour']
      footer.circle_colour = f['footer_circle_colour']
      footer.arrow_colour = f['footer_arrow_colour']
    except Exception as e:
      print(f"ChartCard footer link skipped: {e}")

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
  def text_width(self): return self._text_width
  @text_width.setter
  def text_width(self, value):
    try:
      self._text_width = float(value) if value not in (None, '') else 33
    except Exception:
      self._text_width = 33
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
  def view_text_colour(self): return self._view_text_colour
  @view_text_colour.setter
  def view_text_colour(self, value):
    self._view_text_colour = value or ''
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
  def phone_scroll(self): return self._phone_scroll
  @phone_scroll.setter
  def phone_scroll(self, value):
    self._phone_scroll = bool(value)
    self._update_look()

  @property
  def figure(self):
    return self.plot.figure
  @figure.setter
  def figure(self, fig):
    self._apply_view(fig)
    self.plot.figure = fig
    self._fit_plot()

  def _fit_plot(self):
    """Make the chart fill the card's width.
    Plotly measures its box only when it first draws. If the card was still settling
    (columns, stacking, the note moving), it keeps that first, too-narrow width.
    'responsive' makes Plotly follow its box from then on, and a resize signal
    (the same one the browser sends when the window changes size) makes every chart
    measure again now that the page has finished laying out."""
    try:
      cfg = dict(self.plot.config or {})
    except Exception:
      cfg = {}
    if not cfg.get('responsive'):
      cfg['responsive'] = True
      try:
        self.plot.config = cfg
      except Exception as e:
        print(f"ChartCard config skipped: {e}")

    _schedule_resize()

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
    self._update_footer()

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
    self.chart_wrap.role = 'v2-chart-scroll' if self._phone_scroll else None
    self._update_columns()
    self._place_note()

  def _top_columns(self):
    """The card's two main columns: [text column, chart column]."""
    node = get_dom_node(self)
    return list(node.querySelectorAll(
      ':scope > .anvil-panel-section > .anvil-panel-section-container > '
      '.anvil-panel-section-gutter > .anvil-panel-row:first-child > .anvil-panel-col'))

  def _update_columns(self):
    """Side layout: text column = text_width %, chart takes the rest. Tags the text
    column (class v2-card-text) so the page can line up cards that sit side by side."""
    try:
      cols = self._top_columns()
      if not cols:
        return
      cols[0].classList.add('v2-card-text')
      if len(cols) > 1:
        w = max(10, min(90, self._text_width))
        cols[0].style.flex = f'0 0 {w}%'
        cols[0].style.maxWidth = f'{w}%'
        cols[1].style.flex = '1 1 0%'
        cols[1].style.maxWidth = f'{100 - w}%'
    except Exception as e:
      print(f"ChartCard columns skipped: {e}")

  def _place_note(self):
    """Stacked layout: move the note under the chart and Download (its own row at the end)."""
    if self._layout != 'stacked' or self._note_moved or in_designer:
      return
    parts = [self.note_box] if getattr(self, 'note_box', None) else [self.note_text, self.note_more_link]
    try:
      for comp in parts:
        comp.remove_from_parent()
        self.add_component(comp, full_width_row=True)
      self._note_moved = True
    except Exception as e:
      print(f"ChartCard note move skipped: {e}")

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
    text   = self._view_text_colour
    for i, btn in enumerate(self._view_buttons):
      on = (i == self.selected_view)
      btn.appearance       = 'filled' if on else 'outlined'
      btn.background_color = colour if on else ''
      btn.text_color       = (text or 'theme:White') if on else (text or colour)
      btn.bold             = on          # the selected view is bold

  def _view_clicked(self, index):
    self.selected_view = index
    self._style_views()
    fig = self.plot.figure
    if fig is not None:
      self._apply_view(fig)
      self.plot.figure = fig
      self._fit_plot()
    labels = self._labels()
    self.raise_event('x-view-change', index=index, label=labels[index] if index < len(labels) else '')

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
          view = int(t.meta['view'])       # set on the server: meta={'view': n}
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


# one shared resize signal for all cards (8 cards drawing at once send it only twice)
_resize_timers = []

def _schedule_resize():
  def nudge(*args):
    try:
      evt = window.document.createEvent('Event')
      evt.initEvent('resize', True, False)
      window.dispatchEvent(evt)
    except Exception as e:
      print(f"ChartCard resize skipped: {e}")
  for t in _resize_timers:
    window.clearTimeout(t)
  del _resize_timers[:]
  _resize_timers.append(window.setTimeout(nudge, 50))
  _resize_timers.append(window.setTimeout(nudge, 600))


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