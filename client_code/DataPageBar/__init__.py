from ._anvil_designer import DataPageBarTemplate
from anvil import *
import plotly.graph_objects as go
import anvil.server
import m3.components as m3
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables
import anvil
from anvil.js import get_dom_node, window


class DataPageBar(DataPageBarTemplate):
  """
  Reusable compact bar for the data pages. It appears once the page's navy header
  scrolls away (DataPageChrome in data_page.py shows it and lines it up); on phones
  the CSS turns it into a bottom tab bar.

  Holds: the page title, "Filters · N" (opens the page's FilterBar
  as a panel), How to use, Pilot notice, Key terms.

  On a page:
    self.chrome = DataPageChrome(self.header_card, self.header_bar, self.sticky_bar)
    self.sticky_bar.connect(self.filter_bar)
    self.sticky_bar.set_event_handler('x-how-click',   self.info_btn_click)
    self.sticky_bar.set_event_handler('x-pilot-click', self.pilot_btn_click)
    self.sticky_bar.set_event_handler('x-terms-click', self.terms_btn_click)

  Properties: title, show_pilot, bar_colour, title_colour,
              filters_colour, filters_text_colour,
              filters_circle, how_circle, pilot_circle, terms_circle (colour behind each icon)
  """

  def __init__(self, **properties):
    self._title = 'Page title'
    self._show_pilot = True
    self._colours = {'bar_colour': '', 'title_colour': '',
                     'filters_colour': '', 'filters_text_colour': '',
                     'filters_circle': '', 'how_circle': '', 'pilot_circle': '', 'terms_circle': ''}
    self._filters = None
    self._ready = False
    self._scroll_js = None
    self.init_components(**properties)
    self._ready = True

    self.role = 'v2-data-sticky-bar'          # the existing sticky-bar CSS (section 9)
    try:
      get_dom_node(self.title_heading).classList.add('v2-bar-title')
      for btn, cls in ((self.filters_btn, 'v2-bar-filters'), (self.how_btn, 'v2-bar-how'),
                       (self.pilot_btn, 'v2-bar-pilot'), (self.terms_btn, 'v2-bar-terms')):
        get_dom_node(btn).classList.add('v2-bar-btn', cls)
      # everything after the title is pushed to the right
      get_dom_node(self.title_heading).closest('.flow-panel-item').classList.add('v2-bar-push')
    except Exception as e:
      print(f"DataPageBar setup skipped: {e}")
    self.filters_btn.visible = False           # until a FilterBar is connected
    self.set_event_handler('show', self._on_show)
    self.set_event_handler('hide', self._on_hide)
    self._update()

  # ==================== PROPERTIES ====================

  @property
  def title(self): return self._title
  @title.setter
  def title(self, v):
    self._title = v or ''
    self._update()

  @property
  def show_pilot(self): return self._show_pilot
  @show_pilot.setter
  def show_pilot(self, v):
    self._show_pilot = bool(v)
    self._update()

  def _colour_prop(name):
    return property(lambda self: self._colours[name],
                    lambda self, v: (self._colours.__setitem__(name, v or ''), self._update()))
  bar_colour          = _colour_prop('bar_colour')
  title_colour        = _colour_prop('title_colour')
  filters_colour      = _colour_prop('filters_colour')
  filters_text_colour = _colour_prop('filters_text_colour')
  filters_circle      = _colour_prop('filters_circle')
  how_circle          = _colour_prop('how_circle')
  pilot_circle        = _colour_prop('pilot_circle')
  terms_circle        = _colour_prop('terms_circle')
  del _colour_prop

  def _update(self):
    if not self._ready:
      return
    # circle behind each icon: the *_circle properties (the icon colour stays the designer's)
    for btn, prop in ((self.filters_btn, 'filters_circle'), (self.how_btn, 'how_circle'),
                      (self.pilot_btn, 'pilot_circle'), (self.terms_btn, 'terms_circle')):
      try:
        dot = _css_colour(self._colours.get(prop))
        style = get_dom_node(btn).style
        if dot:
          style.setProperty('--bar-dot', dot)
        else:
          style.removeProperty('--bar-dot')
      except Exception:
        pass
    self.title_heading.text = self._title
    self.pilot_btn.visible = self._show_pilot
    if self._colours['bar_colour']:
      self.background = self._colours['bar_colour']
    if self._colours['title_colour']:
      self.title_heading.text_color = self._colours['title_colour']
    if self._colours['filters_colour']:
      self.filters_btn.background_color = self._colours['filters_colour']
    if self._colours['filters_text_colour']:
      self.filters_btn.text_color = self._colours['filters_text_colour']
      self.filters_btn.icon_color = self._colours['filters_text_colour']

  # ==================== FILTERS ====================

  def connect(self, filter_bar):
    """Link the page's FilterBar: shows 'Filters · N' and opens the filters as a panel."""
    self._filters = filter_bar
    filter_bar.add_listener(self._show_count)
    self.filters_btn.visible = True
    self._show_count(filter_bar.active_count)

  def _show_count(self, n):
    open_ = self._filters is not None and self._filters.floating
    self.filters_btn.text = (f"Filters · {n}" if n else "Filters")
    self.filters_btn.icon = 'mi:close' if open_ else 'mi:tune'

  def filters_btn_click(self, **event_args):
    if self._filters is None:
      return
    if self._filters.floating:
      self._filters.float_close()
    else:
      self._filters.float_open(get_dom_node(self))
    self._show_count(self._filters.active_count)

  def _on_show(self, **event_args):
    # tells the CSS this page has the bar (phones keep room for it under the footer)
    window.document.body.classList.add('v2-has-page-bar')
    if self._scroll_js is None:
      self._scroll_js = lambda *a: self._close_if_hidden()
      window.addEventListener('scroll', self._scroll_js)

  def _on_hide(self, **event_args):
    window.document.body.classList.remove('v2-has-page-bar')
    if self._scroll_js is not None:
      window.removeEventListener('scroll', self._scroll_js)
      self._scroll_js = None
    if self._filters is not None:
      self._filters.float_close()

  def _close_if_hidden(self):
    """Scrolled back up so the bar went away: put the filters back on the page."""
    if self._filters is None or not self._filters.floating:
      return
    try:
      if not get_dom_node(self).classList.contains('is-shown'):
        self._filters.float_close()
      else:
        self._filters._place()        # follow the bar
    except Exception:
      pass

  # ==================== INFO BUTTONS ====================

  def how_btn_click(self, **event_args):
    self.raise_event('x-how-click')

  def pilot_btn_click(self, **event_args):
    self.raise_event('x-pilot-click')

  def terms_btn_click(self, **event_args):
    self.raise_event('x-terms-click')


def _css_colour(value):
  """'theme:Yellow' -> the theme's hex value; '#F3AF2F' stays as it is."""
  if not value:
    return ''
  if str(value).startswith('theme:'):
    try:
      return anvil.app.theme_colors[value[6:]]
    except Exception:
      return ''
  return value