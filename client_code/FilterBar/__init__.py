from ._anvil_designer import FilterBarTemplate
from anvil import *
import plotly.graph_objects as go
import anvil.server
import m3.components as m3
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables
import anvil
from anvil.js import get_dom_node, window
from anvil_extras.Chip import Chip
from ..filter_manager import FilterManager
from ..filter_config import FILTER_DEBOUNCE_SECONDS, NARROW_SCREEN_PX


class FilterBar(FilterBarTemplate):
  """
  Reusable filters for the data pages (new look): header-style filter labels with a
  count dot on each filter in use, a SELECTED row of removable chips with Clear all,
  and the count line ("Showing 28 of 31 projects").

  Narrower than NARROW_SCREEN_PX (filter_config.py): the filters fold away behind one
  "Filters · N" button (toggle_btn); the count line stays.
  The count line's extra notes (default Scale, anonymity, small sample) go in note_text.

  On a page:
    self.filters = self.filter_bar.setup(on_apply=self.apply_filters, defaults={...})
  It returns the same FilterManager the old build_filter_bar did, so the page's
  get_kwargs / refresh_ui / show_loading / show_count calls stay the same.

  Colours (Properties panel; empty = the CSS default):
    strip_colour, label_colour, underline_colour, dot_colour, dot_text_colour,
    chip_colour, chip_text_colour, chip_border_colour
  """

  def __init__(self, **properties):
    self._colours = {k: '' for k in COLOUR_VARS}
    self._ready = False
    self.manager = None
    self.init_components(**properties)
    self._ready = True
    # roles set here too, so the look doesn't depend on the designer settings
    self.role = 'v2-filter-bar'
    self.strip.role = 'v2-filter-strip'
    self.selected_row.role = 'v2-filter-selected'
    try:
      get_dom_node(self.clear_link).classList.add('fb-clear')
    except Exception:
      pass
    self._apply_colours()
    self._open = False
    self._floating = False
    self._anchor = None
    self._listeners = []
    self._user_changed = False       # True once the reader changes any filter
    self._narrow = None
    self._resize_js = None
    self.set_event_handler('show', self._on_show)
    self.set_event_handler('hide', self._on_hide)

  # ==================== SET UP (called by the page) ====================

  def setup(self, on_apply, defaults=None, project_privacy=False):
    """Build the dropdowns into the strip. Returns the FilterManager."""
    self._on_apply = on_apply

    # wait a moment after the last change, then apply once (same as before)
    self._timer = Timer(interval=0)
    self._timer.set_event_handler('tick', self._tick)
    self.add_component(self._timer)
    self._wired = False

    self.manager = FilterManager(self.strip, on_change=self._changed,
                                 defaults=defaults, project_privacy=project_privacy)

    # The manager writes the chips and the count line into these
    self.manager._count_lbl  = self.count_text
    self.manager._chips_panel = _ChipRow(self.selected_row, self.clear_filter, self)
    self.manager._chips_row  = self.selected_row

    # The count line: first sentence stays in count_text, the notes go to note_text
    original_count = self.manager.show_count
    def show_count(charts, small_warning=True, note=None):
      original_count(charts, small_warning=small_warning, note=note)
      self._split_count()
    self.manager.show_count = show_count

    # After every refresh, also update the count dots on the labels
    original_refresh = self.manager.refresh_ui
    def refresh_ui():
      original_refresh()
      self._update_counts()
      for fn in self._listeners:
        fn(self.active_count)
    self.manager.refresh_ui = refresh_ui

    self._wired = True
    self._update_counts()            # style the labels straight away
    self._layout()
    return self.manager

  def _changed(self):
    if self._wired:
      self._user_changed = True      # from now on, no "excludes … by default" note
      self._timer.interval = FILTER_DEBOUNCE_SECONDS

  def _tick(self, **event_args):
    self._timer.interval = 0
    self._on_apply()

  def clear_filter(self, key):
    """Untick everything in one filter (the × on its chip)."""
    dd = self.manager._dds.get(key)
    if dd is None:
      return
    dd.selected = []
    if key == 'owner_categories':
      self.manager._refresh_subtypes()
    self.manager._on_change()

  def clear_link_click(self, **event_args):
    if self.manager:
      self.manager.reset()

  # ==================== NARROW SCREENS ====================

  def _on_show(self, **event_args):
    if self._resize_js is None:
      self._resize_js = lambda *a: self._layout()
      window.addEventListener('resize', self._resize_js)
    self._layout()

  def _on_hide(self, **event_args):
    if self._resize_js is not None:
      window.removeEventListener('resize', self._resize_js)
      self._resize_js = None

  def toggle_btn_click(self, **event_args):
    self._open = not self._open
    self._layout()

  def _layout(self):
    """Wide: filters always shown. Narrow: one button that opens and closes them."""
    narrow = window.innerWidth < NARROW_SCREEN_PX
    if narrow != self._narrow:
      self._narrow = narrow
      self._open = False
    show = (not narrow) or self._open or self._floating
    self.strip.visible = show
    self.toggle_btn.visible = narrow and not self._floating
    if self._floating:
      self._place()
    if self.manager is not None:
      has_chips = bool(self.manager.get_chips())
      self.selected_row.visible = show and has_chips
    try:
      node = get_dom_node(self)
      node.classList.toggle('fb-narrow', narrow)
    except Exception:
      pass
    self._update_button()
    chips = getattr(self.manager, '_chips_panel', None) if self.manager else None
    if isinstance(chips, _ChipRow):
      chips.fit()

  def _update_button(self):
    n = self.active_count
    label = f"Filters · {n}" if n else "Filters"
    self.toggle_btn.text = label
    self.toggle_btn.icon = 'mi:expand_less' if self._open else 'mi:tune'

  # ==================== FLOATING PANEL (opened from the page bar) ====================

  def add_listener(self, fn):
    """fn(active_count) is called after every filter change (the bar's 'Filters · N')."""
    self._listeners.append(fn)

  @property
  def floating(self):
    return self._floating

  def float_open(self, anchor_node):
    """Show the filters as a panel under the bar (above it on phones), without the
    page jumping: the space the filters leave behind is kept open while they float."""
    if self._floating:
      return
    node = get_dom_node(self)
    holder = node.parentElement
    if holder is not None:
      holder.style.minHeight = f"{holder.getBoundingClientRect().height}px"
    self._anchor = anchor_node
    self._floating = True
    node.classList.add('fb-floating')
    self._layout()

  def float_close(self):
    if not self._floating:
      return
    node = get_dom_node(self)
    node.classList.remove('fb-floating')
    holder = node.parentElement
    if holder is not None:
      holder.style.minHeight = ''
    self._floating = False
    self._layout()
    for fn in self._listeners:
      fn(self.active_count)

  def _place(self):
    """Line the panel up with the bar: under it on wide screens, above it on phones."""
    if self._anchor is None:
      return
    try:
      r = self._anchor.getBoundingClientRect()
      node = get_dom_node(self)
      style = node.style
      # width and left edge: where the filters sit on the page (the bar is narrower)
      holder = node.parentElement
      h = holder.getBoundingClientRect() if holder is not None else r
      style.setProperty('--fb-float-top', f"{r.bottom + 8}px")
      style.setProperty('--fb-float-left', f"{h.left}px")
      style.setProperty('--fb-float-width', f"{h.width}px")
      style.setProperty('--fb-float-bottom', f"{window.innerHeight - r.top}px")
    except Exception as e:
      print(f"FilterBar panel position skipped: {e}")

  # ==================== COUNT LINE ====================

  def _split_count(self):
    """'Showing 5 of 86 projects. The Scale filter excludes …' ->
    count_text: 'Showing 5 of 86 projects.'   note_text: the rest (hidden when empty)."""
    text = self.count_text.text or ''
    # The "excludes … by default" note only shows on first load, before the reader
    # changes anything; after that it is left out.
    if self._user_changed and self.manager is not None:
      for note in self.manager._excluded_notes():
        if 'by default' in note:
          text = text.replace(' ' + note, '').replace(note, '')
    first, sep, rest = text.partition('. ')
    if sep:
      self.count_text.text = first + '.'
      self.note_text.text = rest.strip()
    else:
      self.note_text.text = ''
    self.note_text.visible = bool(self.note_text.text)

  # ==================== COUNT DOTS ====================

  def _update_counts(self):
    """Put each dropdown's number of ticked choices on its button (shown as a dot by the CSS)."""
    if not self.manager:
      return
    for key, dd in self.manager._dds.items():
      n = len(dd.selected or [])
      try:
        node = get_dom_node(dd)
        node.classList.add('fb-dd')         # lets the CSS size it to its label
        btn  = node.querySelector('button')
        txt  = node.querySelector('.button-text')
        if btn is not None:
          btn.classList.add('fb-filter')      # the CSS draws it as a plain underlined label
        for el in (btn, txt):
          if el is None:
            continue
          if n:
            el.setAttribute('data-count', str(n))
          else:
            el.removeAttribute('data-count')
      except Exception as e:
        print(f"FilterBar count skipped: {e}")
    if self._narrow is not None:
      self._layout()

  @property
  def active_count(self):
    """Number of filters with something ticked (for the bar's 'Filters · 2' button)."""
    return self.manager.active_count() if self.manager else 0

  # ==================== COLOUR PROPERTIES ====================

  def _get(name):
    return property(lambda self: self._colours[name],
                    lambda self, v: (self._colours.__setitem__(name, v or ''), self._apply_colours()))

  strip_colour     = _get('strip_colour')
  label_colour     = _get('label_colour')
  underline_colour = _get('underline_colour')
  dot_colour       = _get('dot_colour')
  dot_text_colour  = _get('dot_text_colour')
  chip_colour      = _get('chip_colour')
  chip_text_colour = _get('chip_text_colour')
  chip_border_colour = _get('chip_border_colour')
  del _get

  def _apply_colours(self):
    """Colours become CSS variables on this component; the CSS reads them."""
    if not self._ready:
      return
    try:
      style = get_dom_node(self).style
      for name, var in COLOUR_VARS.items():
        value = _css_colour(self._colours.get(name))
        if value:
          style.setProperty(var, value)
        else:
          style.removeProperty(var)
    except Exception as e:
      print(f"FilterBar colours skipped: {e}")
    if self.manager:
      self.manager.refresh_ui()       # chips pick up their new colour


# property name -> CSS variable the theme reads
COLOUR_VARS = {
  'strip_colour':     '--fb-strip',
  'label_colour':     '--fb-label',
  'underline_colour': '--fb-underline',
  'dot_colour':       '--fb-dot',
  'dot_text_colour':  '--fb-dot-text',
  'chip_colour':      '--fb-chip',
  'chip_text_colour': '--fb-chip-text',
  'chip_border_colour': '--fb-chip-border',
}


class _ChipRow:
  """Stands in for a RepeatingPanel: setting .items rebuilds the chips."""

  def __init__(self, row, on_remove, bar):
    self._row = row                  # selected_row: SELECTED label, chips, Clear all
    self._on_remove = on_remove
    self._bar = bar
    self._items = []
    self._chips = []
    self.expanded = False            # True after "+N more" is clicked
    self._more = Link(text='', font_size=14, bold=True, underline=True,
                      foreground='theme:Navy', visible=False)
    self._more.set_event_handler('click', self._toggle_more)
    try:
      get_dom_node(self._more).classList.add('fb-more')     # drawn as a small outlined pill
    except Exception:
      pass

  @property
  def items(self):
    return self._items

  @items.setter
  def items(self, chips):
    """One chip per filter, e.g. "Province: Alberta, Manitoba +5" (× clears that filter)."""
    self._items = list(chips)
    for old in self._chips:
      old.remove_from_parent()
    self._chips = []
    bg = _css_colour(self._bar._colours.get('chip_colour')) or '#D3EBEC'
    fg = _css_colour(self._bar._colours.get('chip_text_colour')) or '#0A3834'
    groups = {}                      # key -> (chip prefix, [values]) in filter order
    for item in self._items:
      key, value = item['tag']
      prefix = item['text'].split(':')[0]
      groups.setdefault(key, (prefix, []))[1].append(value)
    for key, (prefix, values) in groups.items():
      text = f"{prefix}: {_short_list(values)}"
      chip = Chip(text=text, background=bg, foreground=fg,
                  spacing_above='none', spacing_below='none')
      chip.tooltip = f"{prefix}: " + ", ".join(values)
      chip.set_event_handler('close_click', self._clearer(key))
      # chips go in the same row, between "SELECTED" and "Clear all"
      self._row.add_component(chip, index=1 + len(self._chips))
      self._chips.append(chip)
      try:
        get_dom_node(chip).classList.add('fb-chip')
      except Exception:
        pass
    # "+N more" goes right after the chips
    self._more.remove_from_parent()
    self._row.add_component(self._more, index=1 + len(self._chips))
    window.setTimeout(lambda *a: self.fit(), 0)

  def _toggle_more(self, **event_args):
    self.expanded = not self.expanded
    self.fit()

  def fit(self):
    """Keep the SELECTED row to one line: chips that would start a second line are
    hidden behind "+N more" (click to show them all, "Show less" to fold again).
    On narrow screens (the open Filters list) every chip shows."""
    chips = self._chips
    for c in chips:
      c.visible = True
    self._more.visible = False
    if not chips:
      return
    if self.expanded or self._bar._narrow:
      if self.expanded:
        self._more.text, self._more.visible = 'Show less', True
      return

    def line(comp):
      try:
        node = get_dom_node(comp)
        item = node.closest('.flow-panel-item') or node
        return item.offsetTop
      except Exception:
        return 0

    first = line(self._bar.selected_label)
    clear = self._bar.clear_link

    def fits():
      ends = [c for c in chips if c.visible] + [clear] + ([self._more] if self._more.visible else [])
      return all(abs(line(c) - first) < 8 for c in ends)

    if fits():
      return
    hidden = 0
    for c in reversed(chips[1:]):          # always keep at least one chip
      c.visible = False
      hidden += 1
      self._more.text = f"+{hidden} more"
      self._more.visible = True
      if fits():
        break

  def _clearer(self, key):
    def handler(**event_args):
      self._on_remove(key)
    return handler


CHIP_MAX_CHARS = 34    # a chip lists values up to about this many characters, then "+N"

def _short_list(values):
  """'Alberta, Manitoba +5' -- as many values as fit in CHIP_MAX_CHARS, then a count.
  Brackets are left out to keep chips short: 'Micro (< $100K)' -> 'Micro' (the tooltip
  still has the full names)."""
  import re
  values = [re.sub(r'\s*\([^)]*\)', '', str(v)).strip() or str(v) for v in values]
  shown, length = [], 0
  for v in values:
    add = len(v) + (2 if shown else 0)
    if shown and length + add > CHIP_MAX_CHARS:
      break
    shown.append(v)
    length += add
  rest = len(values) - len(shown)
  return ", ".join(shown) + (f" +{rest}" if rest else "")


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