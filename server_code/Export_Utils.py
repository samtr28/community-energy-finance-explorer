"""
Export_Utils.py — Server module
================================
Two responsibilities:
  1. apply_display_template(fig) — consistent visual style for all Plotly figures
  2. export_figure_from_bytes()  — decorates captured PNG for download

Export layout:
  ┌────────────────────────────────────────────────────────┐
  │  Who provides capital?                                 │  ← title: the card's heading
  │  Sources of capital by provider type, by dollar amount │  ← the chart's own title + the view
  │                                                        │    (both optional)
  │  Based on 42 of 86 projects · Downloaded ... · CAD     │  ← details line (grey)
  │  FILTERS  (Scale: Small) (Province: BC) (Stage: Plan)  │  ← one grey pill per filter,
  │                                                        │    wraps onto more lines
  │  ──────────────────────────────────────────────────    │  ← thin divider
  │       chart image (no title)                           │
  ├─[GREY STRIP]───────────────────────────────────────────┤
  │  Source: Community Energy Finance Navigator · site URL [LOGO]│  ← navy text, colour logo
  │  Impact Investing Hub and ACET, Univ. of Victoria      │
  └────────────────────────────────────────────────────────┘

Usage in any page server module:
    from .Export_Utils import export_figure_from_bytes, apply_display_template
"""

import anvil.server
import anvil.media
import anvil.http
import base64
import io
from datetime import date
from PIL import Image, ImageDraw, ImageFont

from .config import (
FONT_FAMILY, FONT_SIZE, FONT_COLOR,
TITLE_FONT_FAMILY, TITLE_SIZE, TITLE_PAD_B, MARGIN_TOP
)


# ==================== DISPLAY TEMPLATE ====================

def apply_display_template(fig):
  """
  Apply a consistent visual style to any Plotly figure.
  Annotation fonts only set where not already explicitly defined.
  """
  fig.update_layout(
    plot_bgcolor='rgba(0,0,0,0)',
    paper_bgcolor='rgba(0,0,0,0)',
    font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR),
    title=dict(
      font=dict(family=TITLE_FONT_FAMILY, size=TITLE_SIZE, color=FONT_COLOR),
      x=0.01, xanchor='left',
      y=0.98, yanchor='top',
      pad=dict(b=TITLE_PAD_B),
    ),
    xaxis=dict(tickfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
    yaxis=dict(tickfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
    legend=dict(font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
    margin=dict(t=MARGIN_TOP),
    modebar=dict(
      remove=[
        'toImage', 'zoom2d', 'pan2d', 'select2d',
        'lasso2d', 'zoomIn2d', 'zoomOut2d', 'autoScale2d',
      ]
    ),
  )
  for ann in fig.layout.annotations:
    if ann.font.size   is None: ann.font.size   = FONT_SIZE
    if ann.font.family is None: ann.font.family = FONT_FAMILY
    if ann.font.color  is None: ann.font.color  = FONT_COLOR
  return fig


# ==================== EXPORT DECORATION ====================

# ── Theme asset files (paths inside Theme > Assets; folders are fine) ──
LOGO_ASSET     = 'Logos/IIH Logo - Horizontal - Full Colour - small.png'   # colour logo, sits on light grey
# Liberation Sans has the same letter widths as Arial, the font the site and the charts
# use. (A list, so a backup font could be added after it.)
FONT_REGULAR   = ['Fonts/LiberationSans-Regular.ttf']
FONT_BOLD_FILE = ['Fonts/LiberationSans-Bold.ttf']

# Cache fetched asset bytes for the lifetime of the server process
_ASSET_CACHE = {}


def _fetch_asset(filename):
  """Fetch a Theme Asset's raw bytes via /_/theme/<path>. Cached on first call.
  Spaces and other characters in the path are URL-encoded, so folders and file
  names with spaces work."""
  if filename in _ASSET_CACHE:
    return _ASSET_CACHE[filename]
  try:
    from urllib.parse import quote
    url   = anvil.server.get_app_origin() + '/_/theme/' + quote(filename)
    media = anvil.http.request(url, json=False)
    data  = media.get_bytes()
    _ASSET_CACHE[filename] = data
    return data
  except Exception as e:
    print(f"Theme asset fetch failed for '{filename}': {e}")
    _ASSET_CACHE[filename] = None
    return None


# ── Brand colours (from the theme palette) ──
NAVY          = '#182C56'
NAVY_LIGHTER  = '#465578'   # Navy Lighter 1: subtitle
NAVY_LINE     = '#D1D5DD'   # Navy Lightest 2: divider
TEAL          = '#0FAFB9'
PILL_BG       = '#F3F5F7'   # Supporting Neutral 2: filter pills
PILL_BORDER   = '#D1D5DD'

# ── Sizes (the chart image is captured at 2x, so these are 2x screen sizes) ──
SIDE_PAD        = 64     # px left/right of everything
TOP_LINE_H      = 0      # coloured line at the very top (0 = none; e.g. 10 for a thin line)
TOP_LINE_COLOUR = TEAL
HEADER_TOP_PAD  = 56     # top edge -> title
TITLE_TEXT_SIZE = 48     # chart title
CHART_SUB_SIZE  = 32     # the chart's own title, under the main title
SUBTITLE_SIZE   = 26     # details line
FILTER_SIZE     = 26
LINE_GAP        = 16     # between title, subtitle and filters
PILL_PAD_X      = 20
PILL_PAD_Y      = 10
PILL_GAP        = 12     # between pills (both ways)
DIVIDER_GAP     = 32     # space above the divider
DIVIDER_GAP_B   = 12     # space below the divider (the chart has its own small margin too)
CHART_PAD_B     = 24     # under the chart, before the navy strip

# ── Bottom strip (light grey, thin line on top) ──
STRIP_COLOUR     = PILL_BG     # Supporting Neutral 2
STRIP_LINE       = NAVY_LINE   # thin line between the chart and the strip
STRIP_H          = 170
LOGO_MAX_HEIGHT  = 78
LOGO_MAX_WIDTH   = 700
SOURCE_TEXT      = 'Source: Community Energy Finance Navigator'
# Web address printed after the source. Leave empty to use the app's own address
# (on a custom domain that is the custom domain). Write it without https://
SITE_URL         = 'community-energy-finance.rs.uvic.ca'
SOURCE_TEXT_2    = ('Impact Investing Hub and Accelerating Community Energy '
                    'Transformation (ACET), University of Victoria')
SOURCE_TEXT_SIZE = 26
SOURCE_TEXT_2_SIZE = 22
SOURCE_COLOR     = NAVY
SOURCE_COLOR_2   = NAVY_LIGHTER   # softer second line


def _load_font(size, bold=False):
  """Load the first font that exists in theme assets, at the given size."""
  for filename in (FONT_BOLD_FILE if bold else FONT_REGULAR):
    font_bytes = _fetch_asset(filename)
    if font_bytes:
      try:
        return ImageFont.truetype(io.BytesIO(font_bytes), size)
      except Exception as e:
        print(f"Font '{filename}' could not be parsed by PIL: {e}")
  print("WARNING: no export font found in theme assets.")
  return ImageFont.load_default()


def _resize_logo(logo, max_h, max_w):
  """Resize a PIL image to fit within max_h x max_w, keeping its shape."""
  ratio = min(max_h / logo.height, max_w / logo.width)
  return logo.resize((int(logo.width * ratio), int(logo.height * ratio)), Image.LANCZOS)


def _wrap_words(draw, text, font, max_w):
  """Split text into lines no wider than max_w."""
  words, lines, line = text.split(), [], ''
  for w in words:
    test = (line + ' ' + w).strip()
    if line and draw.textlength(test, font=font) > max_w:
      lines.append(line)
      line = w
    else:
      line = test
  if line:
    lines.append(line)
  return lines or ['']


def _no_brackets(text):
  """'Micro (< $100K), Small ($100K-$1M)' -> 'Micro, Small'"""
  import re
  return re.sub(r'\s*\([^)]*\)', '', str(text)).strip()


def _site_url():
  """The address to print: SITE_URL, else the app's own address, without https://."""
  url = SITE_URL
  if not url:
    try:
      url = anvil.server.get_app_origin() or ''
    except Exception:
      url = ''
  for prefix in ('https://', 'http://', 'www.'):
    if url.startswith(prefix):
      url = url[len(prefix):]
  return url.rstrip('/')


def _layout_pills(draw, x0, max_w, items, font_label, font_pill, label='FILTERS'):
  """Work out where the label and each pill go. Returns (placements, height).
  placements: list of (kind, x, y, text) with y relative to the top of the pill block."""
  pill_h = FILTER_SIZE + PILL_PAD_Y * 2
  x, y   = x0, 0
  out    = [('label', x, (pill_h - FILTER_SIZE) // 2, label)]
  x     += draw.textlength(label, font=font_label) + PILL_GAP * 2
  for text in items:
    w = draw.textlength(text, font=font_pill) + PILL_PAD_X * 2
    if x + w > x0 + max_w and x > x0:
      x  = x0
      y += pill_h + PILL_GAP
    out.append(('pill', x, y, text))
    x += w + PILL_GAP
  return out, y + pill_h


def add_logo_and_filters_pil(img_bytes, active_filters, chart_title='', chart_subtitle='',
                             view='', project_note='', footnote='', currency=True):
  """
  Decorate a raw PNG:
    teal line, title, subtitle, filter pills, divider, chart, navy strip with
    the source on the left and the white logo on the right.
  """
  img = Image.open(io.BytesIO(img_bytes)).convert('RGBA')
  chart_w, chart_h = img.size
  canvas_w = chart_w + SIDE_PAD * 2
  text_w   = canvas_w - SIDE_PAD * 2

  font_title  = _load_font(TITLE_TEXT_SIZE,  bold=True)
  font_chsub  = _load_font(CHART_SUB_SIZE)
  font_sub    = _load_font(SUBTITLE_SIZE)
  font_src2   = _load_font(SOURCE_TEXT_2_SIZE)
  font_url    = _load_font(SOURCE_TEXT_SIZE)
  font_label  = _load_font(FILTER_SIZE - 4,  bold=True)
  font_pill   = _load_font(FILTER_SIZE)
  font_source = _load_font(SOURCE_TEXT_SIZE, bold=True)

  measure = ImageDraw.Draw(Image.new('RGBA', (1, 1)))

  # ── text that goes in the header ──
  title_lines = _wrap_words(measure, chart_title or '', font_title, text_w) if chart_title else []
  # the chart's own title, with the view after it ("..., by dollar amount")
  chsub = (chart_subtitle or '').strip()
  if view:
    v = view.strip()
    chsub = f'{chsub}, {v.lower()}' if chsub else v
  chsub_lines = _wrap_words(measure, chsub, font_chsub, text_w) if chsub else []
  today = date.today()
  bits = [project_note] if project_note else []
  bits.append(f"Survey-based data downloaded on {today.strftime('%B')} {today.day}, {today.year}")
  if currency:
    bits.append('All amounts in CAD')
  subtitle_lines = _wrap_words(measure, '  ·  '.join(bits), font_sub, text_w)
  # pills: brackets dropped to keep them short ("Micro (< $100K)" -> "Micro")
  parts = [f'{k}: {_no_brackets(v)}' for k, v in (active_filters or {}).items()
           if v and v != 'All']
  if active_filters:
    if not parts:
      parts = ['None (all projects)']
    pills, pills_h = _layout_pills(measure, SIDE_PAD, text_w, parts, font_label, font_pill)
  else:
    pills, pills_h = [], 0          # page without filters (e.g. Overview): no filter row

  title_line_h = int(TITLE_TEXT_SIZE * 1.25)
  chsub_line_h = int(CHART_SUB_SIZE * 1.3)
  sub_line_h   = int(SUBTITLE_SIZE * 1.4)
  header_h = (TOP_LINE_H + HEADER_TOP_PAD
              + len(title_lines) * title_line_h + (LINE_GAP if title_lines else 0)
              + len(chsub_lines) * chsub_line_h + (LINE_GAP if chsub_lines else 0)
              + len(subtitle_lines) * sub_line_h + LINE_GAP
              + (pills_h if pills else -LINE_GAP)
              + DIVIDER_GAP + DIVIDER_GAP_B + 2)

  # optional note under the chart (e.g. the treemap's tiles too small to label)
  foot_lines = _wrap_words(measure, footnote, font_sub, text_w) if footnote else []
  foot_h = len(foot_lines) * sub_line_h + (LINE_GAP if foot_lines else 0)

  total_h = header_h + chart_h + foot_h + CHART_PAD_B + STRIP_H

  # ── canvas ──
  canvas = Image.new('RGBA', (canvas_w, total_h), 'white')
  draw   = ImageDraw.Draw(canvas)

  # optional coloured line along the top
  if TOP_LINE_H:
    draw.rectangle([0, 0, canvas_w, TOP_LINE_H], fill=TOP_LINE_COLOUR)

  y = TOP_LINE_H + HEADER_TOP_PAD
  for line in title_lines:
    draw.text((SIDE_PAD, y), line, fill=NAVY, font=font_title)
    y += title_line_h
  if title_lines:
    y += LINE_GAP

  for line in chsub_lines:
    draw.text((SIDE_PAD, y), line, fill=NAVY, font=font_chsub)
    y += chsub_line_h
  if chsub_lines:
    y += LINE_GAP

  for line in subtitle_lines:
    draw.text((SIDE_PAD, y), line, fill=NAVY_LIGHTER, font=font_sub)
    y += sub_line_h
  y += LINE_GAP

  # FILTERS label + pills
  pill_h = FILTER_SIZE + PILL_PAD_Y * 2
  def draw_pills(placements, top, bg, border):
    for kind, px, py, text in placements:
      if kind == 'label':
        draw.text((px, top + py + 2), text, fill=NAVY_LIGHTER, font=font_label)
      else:
        w = draw.textlength(text, font=font_pill) + PILL_PAD_X * 2
        draw.rounded_rectangle([px, top + py, px + w, top + py + pill_h],
                               radius=pill_h // 2, fill=bg, outline=border, width=2)
        draw.text((px + PILL_PAD_X, top + py + PILL_PAD_Y - 2), text, fill=NAVY, font=font_pill)
  if pills:
    draw_pills(pills, y, PILL_BG, PILL_BORDER)
    y += pills_h + DIVIDER_GAP
  else:
    y += DIVIDER_GAP - LINE_GAP

  # thin divider
  draw.rectangle([SIDE_PAD, y, canvas_w - SIDE_PAD, y + 2], fill=NAVY_LINE)
  y += 2 + DIVIDER_GAP_B

  # chart
  canvas.paste(img, (SIDE_PAD, y), img)
  y += chart_h
  if foot_lines:
    y += LINE_GAP
    for line in foot_lines:
      draw.text((SIDE_PAD, y), line, fill=NAVY_LIGHTER, font=font_sub)
      y += sub_line_h
  y += CHART_PAD_B

  # ── navy strip: source left, logo right ──
  draw.rectangle([0, y, canvas_w, total_h], fill=STRIP_COLOUR)
  draw.rectangle([0, y, canvas_w, y + 2], fill=STRIP_LINE)
  text_block_h = SOURCE_TEXT_SIZE + 12 + SOURCE_TEXT_2_SIZE
  ty = y + (STRIP_H - text_block_h) // 2 - 2
  draw.text((SIDE_PAD, ty), SOURCE_TEXT, fill=SOURCE_COLOR, font=font_source)
  site = _site_url()
  if site:
    sx = SIDE_PAD + draw.textlength(SOURCE_TEXT, font=font_source)
    draw.text((sx, ty), f'  ·  {site}', fill=SOURCE_COLOR, font=font_url)
  draw.text((SIDE_PAD, ty + SOURCE_TEXT_SIZE + 12), SOURCE_TEXT_2, fill=SOURCE_COLOR_2,
            font=font_src2)

  logo_bytes = _fetch_asset(LOGO_ASSET)
  if logo_bytes:
    try:
      logo = _resize_logo(Image.open(io.BytesIO(logo_bytes)).convert('RGBA'),
                          LOGO_MAX_HEIGHT, LOGO_MAX_WIDTH)
      lw, lh = logo.size
      canvas.paste(logo, (canvas_w - lw - SIDE_PAD, y + (STRIP_H - lh) // 2), logo)
    except Exception as e:
      print(f"Logo decode failed: {e}")

  out = io.BytesIO()
  canvas.convert('RGB').save(out, format='PNG')
  return out.getvalue()


# ==================== PUBLIC ENTRY POINT ====================

def export_figure_from_bytes(img_b64, active_filters, filename='chart_export.png',
                             chart_title='', chart_subtitle='', view='', project_note='',
                             footnote='', currency=True):
  """
  Entry point called by every page's export server callable.

  Args:
    img_b64:        base64-encoded PNG string captured by the browser
    active_filters: dict of human-readable filter label -> value strings
    filename:       download filename for the output PNG
    chart_title:    title shown at the top of the image
    chart_subtitle: optional smaller line under the title
    view:           optional view name, added after the chart's own title
    project_note:   optional 'Based on N of M projects ...' text for the details line
    footnote:       optional grey note under the chart
    currency:       False leaves 'All amounts in CAD' out (charts with no dollar amounts)

  Returns:
    anvil.BlobMedia ready for anvil.download() on the client
  """
  decorated = add_logo_and_filters_pil(
    base64.b64decode(img_b64),
    active_filters,
    chart_title=chart_title,
    chart_subtitle=chart_subtitle,
    view=view,
    project_note=project_note,
    footnote=footnote,
    currency=currency,
  )
  return anvil.BlobMedia('image/png', decorated, name=filename)


@anvil.server.callable
def export_chart(chart_key, img_b64, active_filters, chart_title='', chart_subtitle='',
                 view='', project_note='', filename='', footnote='', currency=True):
  """Download callable any page can use (Overview v2 and the next data pages), so a
  page doesn't need its own export function. Only the chart picture and its labels
  come in; no survey rows."""
  return export_figure_from_bytes(
    img_b64,
    active_filters,
    filename=filename or f'{chart_key}_export.png',
    chart_title=chart_title,
    chart_subtitle=chart_subtitle,
    view=view,
    project_note=project_note,
    footnote=footnote,
    currency=currency,
  )