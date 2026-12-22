from ._anvil_designer import LinkCardTemplate
from anvil import *
import m3.components as m3
import anvil
from anvil.js import get_dom_node, window


class LinkCard(LinkCardTemplate):
  """
  Reusable link card (Blank Panel custom component, like FilterBar and DataPageBar):
  an icon in a circle, a title, a short description and a round arrow on the right.
  The whole card is clickable. Look: theme.css section 8 (v2-link-card) + section 12.

  Designer children (inside the LinkCard form):
    title_link        M3 Link  (title + icon)
    description_text  M3 Text

  Properties (set on each card in the page designer):
    title             the card's title
    description       one or two sentences under the title
    icon              picked from the dropdown (e.g. mi:map)
    url               web address to open in a new tab (e.g. a survey). Empty = the card
                      raises its click event instead (bind it in the designer). An address
                      gets a diagonal arrow, a page link a straight one.
    fill_height       fill the height of its row and centre the text (number row, bottom
                      row); off = as tall as its text
    Sizes (numbers in px; 0 or empty = the default):
      title_size        title text size        (default 18)
      title_bold        title in bold          (default on)
      description_size  description text size  (default 16)
      icon_size         icon size; the circle grows with it (default 24)
    Colours (all can be left empty):
      card_background   card colour            (empty = white)
      background_opacity  how strong the card colour is, 0-100 % (empty or 100 = solid)
      title_colour      title                  (empty = as designed in LinkCard)
      icon_colour       icon                   (empty = title colour)
      text_colour       description            (empty = as designed in LinkCard)
      circle_colour     circle behind the icon (empty = white with a thin outline)
      edge_colour       coloured top edge + soft shadow, like the chart cards (empty = Navy)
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
    self._title_size = 0
    self._title_bold = True
    self._description_size = 0
    self._icon_size = 0
    self._background_opacity = 100
    self._colours = {'card_background': '', 'title_colour': '', 'icon_colour': '',
                     'text_colour': '', 'circle_colour': '', 'edge_colour': '',
                     'arrow_colour': ''}
    self._designed = {}
    self._ready = False
    self.init_components(**properties)
    self._designed = {
      'title_colour': self.title_link.text_color,
      'text_colour':  self.description_text.text_color,
    }
    self._ready = True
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
  title_size       = _prop('title_size')
  title_bold       = _prop('title_bold')
  description_size = _prop('description_size')
  icon_size        = _prop('icon_size')
  background_opacity = _prop('background_opacity')
  del _prop

  def _colour_prop(name):
    return property(lambda self: self._colours[name],
                    lambda self, v: (self._colours.__setitem__(name, v or ''), self._update()))
  card_background = _colour_prop('card_background')
  title_colour    = _colour_prop('title_colour')
  icon_colour     = _colour_prop('icon_colour')
  text_colour     = _colour_prop('text_colour')
  circle_colour   = _colour_prop('circle_colour')
  edge_colour     = _colour_prop('edge_colour')
  arrow_colour    = _colour_prop('arrow_colour')
  del _colour_prop

  # ==================== LOOK ====================

  def _update(self):
    if not self._ready:
      return
    c = self._colours
    self.title_link.text = self._title or ''
    self.title_link.icon = (self._icon or '').strip()
    self.description_text.text = self._description or ''
    self.description_text.visible = bool(self._description)

    self.role = ['v2-link-card', 'v2-stat-card'] if self._fill_height else ['v2-link-card']
    # card colour: solid through the panel's Background, or see-through (opacity < 100)
    # by mixing the colour with transparent
    opacity = self._background_opacity
    try:
      opacity = max(0, min(100, float(opacity))) if opacity not in (None, '') else 100
    except Exception:
      opacity = 100
    bg_css = _css_colour(c['card_background'])
    see_through = bool(bg_css) and opacity < 100
    self.background = '' if see_through else (c['card_background'] or '')

    title_col = c['title_colour'] or self._designed.get('title_colour') or ''
    self.title_link.text_color = title_col
    self.title_link.icon_color = c['icon_colour'] or title_col
    self.description_text.text_color = c['text_colour'] or self._designed.get('text_colour') or ''
    try:
      node = get_dom_node(self)
      node.classList.add('v2-lc')
      node.classList.toggle('is-external', bool(self._url))
      node.classList.add('has-edge')            # every card has the top edge (Navy by default)
      for var, size in (('--lc-title-size', self._title_size),
                        ('--lc-text-size', self._description_size),
                        ('--lc-icon-size', self._icon_size)):
        if size:
          node.style.setProperty(var, f'{float(size):g}px')
        else:
          node.style.removeProperty(var)
      node.style.setProperty('--lc-title-weight', '700' if self._title_bold else '400')
      if see_through:
        node.style.setProperty('background-color',
                               f'color-mix(in srgb, {bg_css} {opacity:g}%, transparent)')
      elif not c['card_background']:
        node.style.removeProperty('background-color')
      defaults = {'edge_colour': 'theme:Navy'}
      for var, key in (('--lc-edge', 'edge_colour'), ('--lc-circle', 'circle_colour'),
                       ('--lc-arrow', 'arrow_colour')):
        value = _css_colour(c[key] or defaults.get(key, ''))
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