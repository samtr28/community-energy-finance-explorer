# data_page.py — Client module (new file in client_code)
# ======================================================
# Shared behaviour for the data pages (Capital Explorer v2 first, then Ownership
# Explorer and Outcomes & Impacts):
#   - DataPageChrome: the compact header bar that appears on scroll, and
#     "Read more / Read less" on long text
#   - strip_title(): hides a Plotly title on screen (the card heading replaces it)
#     and returns it so the download can still use it
#   - draw_dot_grid(): the "Is yours one of them?" dots
#   - lines up chart cards that sit side by side in a v2-equal-height row (their text
#     parts get the same height, so the charts start at the same line)
#
# Everything here only adds inline styles or the class "is-shown"; the look lives in
# theme.css section 9 and in the designer.

from anvil.js import window, get_dom_node


# ==================== HEADER + READ MORE ====================

class DataPageChrome:
  """
  Usage in a form:
    self.chrome = DataPageChrome(self.header_card, self.header_bar, self.sticky_bar)
    self.chrome.add_read_more(self.sankey_text, self.sankey_more_link, lines=3)
    ...
    form_show: self.chrome.attach()
    form_hide: self.chrome.detach()
  """

  def __init__(self, header_card, header_bar, sticky_bar):
    self._card  = header_card     # grey rounded header (bar takes its left edge and width)
    self._strip = header_bar      # navy strip; the bar appears once this scrolls away
    self._bar   = sticky_bar      # FlowPanel with role v2-data-sticky-bar
    self._read_more = []
    self._shown     = None
    self._active    = False
    self._listening = False

  # ---------- lifecycle ----------

  def attach(self):
    """Call from form_show."""
    self._active = True
    if not self._listening:
      # added once for the life of the form; the _active flag stops them working
      # while another page is open
      self._listening = True
      window.addEventListener('scroll', self._on_scroll)
      window.addEventListener('resize', self._on_resize)
    self.refresh()

  def detach(self):
    """Call from form_hide."""
    self._active = False
    self._set_shown(False)

  def refresh(self):
    """Re-measure everything (after text or charts change size)."""
    self._on_resize()

  # ---------- sticky bar ----------

  def _on_scroll(self, *args):
    if not self._active:
      return
    try:
      app_bar = window.document.querySelector('.app-bar')
      top     = app_bar.getBoundingClientRect().bottom if app_bar else 0
      strip   = get_dom_node(self._strip).getBoundingClientRect()
      show    = strip.bottom < top
      if show:
        card = get_dom_node(self._card).getBoundingClientRect()
        bar  = get_dom_node(self._bar)
        bar.style.setProperty('--data-bar-top',   f'{top}px')
        bar.style.setProperty('--data-bar-left',  f'{card.left}px')
        bar.style.setProperty('--data-bar-width', f'{card.width}px')
      self._set_shown(show)
    except Exception as e:
      print(f"Sticky header skipped: {e}")

  def _set_shown(self, show):
    if show == self._shown:
      return
    self._shown = show
    bar = get_dom_node(self._bar)
    if show:
      bar.classList.add('is-shown')
    else:
      bar.classList.remove('is-shown')
    bar.setAttribute('aria-hidden', 'false' if show else 'true')

  def _on_resize(self, *args):
    if not self._active:
      return
    for item in self._read_more:
      item['apply']()
    self._align_cards()
    self._shown = None          # force the bar to re-position
    self._on_scroll()

  # ---------- line up chart cards ----------

  def _align_cards(self):
    """
    In rows with the role v2-equal-height, ChartCards that sit side by side get text
    parts (title + description) of the same height, so their charts start at the same
    line. Cards that have stacked (narrow screens) are left alone.
    """
    try:
      for row in window.document.querySelectorAll('.anvil-role-v2-equal-height'):
        texts = list(row.querySelectorAll('.v2-card-text'))
        for t in texts:
          t.style.minHeight = ''
        if len(texts) < 2:
          continue
        # group by the line they start on (side by side = same top)
        groups = {}
        for t in texts:
          top = round(t.getBoundingClientRect().top / 4)
          groups.setdefault(top, []).append(t)
        for group in groups.values():
          if len(group) < 2:
            continue
          tallest = max(t.getBoundingClientRect().height for t in group)
          for t in group:
            t.style.minHeight = f'{tallest}px'
    except Exception as e:
      print(f"Card alignment skipped: {e}")

  # ---------- read more ----------

  def add_read_more(self, text_comp, link_comp, lines=3):
    """
    Clamp `text_comp` (Text or RichText) to `lines` lines. `link_comp` (a Link under
    the text) toggles Read more / Read less, and hides itself when the text fits.
    """
    if text_comp is None or link_comp is None:
      return
    state = {'open': False}
    node  = get_dom_node(text_comp)

    def line_height():
      el = node.querySelector('p, .anvil-m3-text') or node
      cs = window.getComputedStyle(el)
      try:
        return float(str(cs.lineHeight).replace('px', ''))
      except Exception:
        return float(str(cs.fontSize).replace('px', '')) * 1.5

    def cut_height():
      """
      Height that shows exactly `lines` whole lines (paragraph gaps included),
      or None if the text already fits in `lines` lines.
      """
      lh  = line_height()
      top = node.getBoundingClientRect().top
      rng = window.document.createRange()
      rng.selectNodeContents(node)
      bottoms = []
      for r in rng.getClientRects():
        if r.height > 0 and r.width > 0:
          bottoms.append(r.bottom - top)
      bottoms.sort()
      line_ends = []                    # one entry per visual line
      for b in bottoms:
        if not line_ends or b - line_ends[-1] > lh * 0.5:
          line_ends.append(b)
      if len(line_ends) <= lines:
        return None
      # text boxes end a little above the line box; add the leading back
      return round(line_ends[lines - 1] + lh * 0.25)

    def clear():
      node.style.maxHeight = ''
      node.style.overflow  = ''
      node.style.webkitMaskImage = ''
      node.style.maskImage = ''

    def apply():
      if state['open']:
        clear()
        link_comp.text, link_comp.icon = 'Read less', 'mi:expand_less'
        link_comp.visible = True
        return
      clear()
      if not node.scrollHeight:
        return                       # not on screen yet; measured again on show/resize
      try:
        limit = cut_height()
      except Exception as e:
        print(f"Read more measuring fell back: {e}")
        limit = round(line_height() * lines)
        if node.scrollHeight <= limit + 4:
          limit = None
      if limit is None:              # fits: no clamp, no link
        link_comp.visible = False
        return
      # only the last visible line fades out
      fade = f'linear-gradient(to bottom, #000 calc(100% - {round(line_height())}px), rgba(0,0,0,0.25))'
      node.style.overflow  = 'hidden'
      node.style.maxHeight = f'{limit}px'
      node.style.webkitMaskImage = fade
      node.style.maskImage = fade
      link_comp.text, link_comp.icon = 'Read more', 'mi:expand_more'
      link_comp.visible = True

    def toggle(**event_args):
      state['open'] = not state['open']
      apply()
      self._align_cards()

    link_comp.set_event_handler('click', toggle)
    self._read_more.append({'apply': apply})
    apply()


# ==================== CHART TITLES ====================

def strip_title(fig, margin_top=None):
  """
  Blank the Plotly title on screen (the card heading shows the title instead) and
  return the original text, so the download can still put it in the image banner.
  "No data ..." messages are kept on screen.
  """
  title = ''
  try:
    title = fig.layout.title.text or ''
  except Exception:
    return ''
  if not title or title.lower().startswith('no '):
    return title
  try:
    fig.layout.title.text = ''
    if margin_top is not None:
      fig.layout.margin.t = margin_top
  except Exception as e:
    print(f"Title strip skipped: {e}")
  return title


# ==================== DOT GRID ====================

_DOT_OPACITY = [0.45, 0.84, 0.67, 0.51, 0.89, 0.73, 0.56, 0.95, 0.78, 0.61]

def draw_dot_grid(component, n, size=14, gap=7):
  """
  Draw n teal dots plus one dashed yellow "yours" dot inside `component`
  (an empty Spacer). Colours follow the Round 5 mockup and the brand teal tints.
  """
  dots = []
  for i in range(int(n or 0)):
    colour  = '#3FBFC7' if i % 7 == 0 else '#0FAFB9'
    opacity = _DOT_OPACITY[i % len(_DOT_OPACITY)]
    dots.append(
      f'<span style="width:{size}px;height:{size}px;border-radius:50%;'
      f'background:{colour};opacity:{opacity}"></span>'
    )
  dots.append(
    f'<span style="width:{size}px;height:{size}px;border-radius:50%;box-sizing:border-box;'
    f'border:2px dashed #F5AA1C;background:#FDEDD2"></span>'
  )
  node = get_dom_node(component)
  node.style.height = 'auto'
  node.setAttribute('aria-hidden', 'true')
  node.innerHTML = (
    f'<div style="display:flex;flex-wrap:wrap;gap:{gap}px">' + ''.join(dots) + '</div>'
  )