from ._anvil_designer import LinkCardTemplate
from anvil import *
import plotly.graph_objects as go
import anvil.server
import m3.components as m3
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables
import anvil
from anvil.js import get_dom_node, window


class LinkCard(LinkCardTemplate):
  """
  Reusable link card: an icon in a circle, a title, a short description and a round
  arrow on the right. The whole card is clickable. Uses the existing v2-link-card CSS
  (theme.css section 8) plus the LinkCard rules (section 12).

  Designer children (inside the LinkCard form):
    title_link        M3 Link  (title + icon)
    description_text  M3 Text

  Properties (set on each card in the page designer):
    title             the card's title
    description       one or two sentences under the title
    icon              e.g. mi:map
    url               web address to open in a new tab (e.g. a survey). Empty = the card
                      raises its click event instead (bind it in the designer, e.g. to
                      open another page). An address gets a ↗ arrow, a page link a →.
    fill_height       fill the height of its row and centre the text (number row,
                      bottom row); off = as tall as its text (stacked link cards)
    Colours (all can be left empty):
      card_background   card colour            (empty = white)
      edge_colour       coloured top edge + soft shadow, like the chart cards (empty = no edge)
      title_colour      title                  (empty = as designed)
      icon_colour       icon                   (empty = title colour)
      circle_colour     circle behind the icon (empty = white with a thin outline)
      text_colour       description            (empty = as designed)
      arrow_colour      round arrow            (empty = title colour)
  Event:
    click             the card was clicked (only when url is empty)
  """

  def __init__(self, **properties):
    self._title = ''
    self._description = ''
    self._icon = ''
    self._url = ''
    self._fill_height = False
    self._colours = {'card_background': '', 'edge_colour': '', 'title_colour': '',
                     'icon_colour': '', 'circle_colour': '', 'text_colour': '',
                     'arrow_colour': ''}
    self._ready = False
    self.init_components(**properties)
    self._ready = True
    self._designed = {
      'title_colour': self.title_link.text_color,
      'text_colour':  self.description_text.text_color,
    }
    self.title_link.set_event_handler('click', self._clicked)
    self._update()

  # ==================== PROPERTIES ====================

  def _prop(name):
    def get(self):
      return getattr(self, '_' + name)
    def set(self, v):
      setattr(self, '_' + name, v)
      self._update()
    return property(get, set)
  title       = _prop('title')
  description = _prop('description')
  icon        = _prop('icon')
  url         = _prop('url')
  fill_height = _prop('fill_height')
  del _prop

  def _colour_prop(name):
    return property(lambda self: self._colours[name],
                    lambda self, v: (self._colours.__setitem__(name, v or ''), self._update()))
  card_background = _colour_prop('card_background')
  edge_colour     = _colour_prop('edge_colour')
  title_colour    = _colour_prop('title_colour')
  icon_colour     = _colour_prop('icon_colour')
  circle_colour   = _colour_prop('circle_colour')
  text_colour     = _colour_prop('text_colour')
  arrow_colour    = _colour_prop('arrow_colour')
  del _colour_prop

  # ==================== LOOK ====================

  def _update(self):
    if not self._ready:
      return
    c = self._colours
    self.title_link.text = self._title or ''
    self.title_link.icon = self._icon or ''
    self.description_text.text = self._description or ''
    self.description_text.visible = bool(self._description)

    self.role = ['v2-link-card', 'v2-stat-card'] if self._fill_height else ['v2-link-card']
    self.background = c['card_background'] or ''

    title_col = c['title_colour'] or (self._designed or {}).get('title_colour') or ''
    self.title_link.text_color = title_col
    self.title_link.icon_color = c['icon_colour'] or title_col
    self.description_text.text_color = (c['text_colour'] or
                                        (self._designed or {}).get('text_colour') or '')
    try:
      node = get_dom_node(self)
      node.classList.add('v2-lc')
      node.classList.toggle('is-external', bool(self._url))
      node.classList.toggle('has-edge', bool(c['edge_colour']))
      for var, key in (('--lc-edge', 'edge_colour'), ('--lc-circle', 'circle_colour'),
                       ('--lc-arrow', 'arrow_colour')):
        value = _css_colour(c[key])
        if value:
          node.style.setProperty(var, value)
        else:
          node.style.removeProperty(var)
    except Exception as e:
      print(f"LinkCard look skipped: {e}")

  # ==================== CLICK ====================

  def _clicked(self, **event_args):
    if self._url:
      window.open(self._url, '_blank')
    else:
      self.raise_event('click')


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