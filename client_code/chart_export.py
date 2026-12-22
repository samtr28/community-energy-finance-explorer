"""
chart_export.py — Client-side chart export module
==================================================
Reusable across all pages. Import and call download_chart() from any form.

Usage in a form:
    from ..chart_export import download_chart

    def download_my_chart_click(self, **event_args):
        download_chart(
            plot_component=self.my_plot,
            chart_key='my_chart',
            active_filters=self._get_active_filters(),
            server_callable='export_my_page_chart',
            button=self.download_btn,    # optional — shows "Downloading..." feedback
            chart_title='My chart',      # optional — the big title at the top of the image
            # optional extras (all can be left out):
            chart_subtitle='Plotly title', # smaller line under the title
            view='By dollar amount',       # shown as a VIEW pill
            project_note='Based on 42 of 86 projects in the pilot dataset',
            page_name='Capital Explorer',  # used in the file name
        )
"""

import anvil.server
from anvil import Notification
from anvil.js import window, get_dom_node, await_promise


# ==================== EXPORT APPEARANCE ====================
# Applied to the figure at export time only — never affects the displayed chart.
# The chart keeps its own fonts and colours (same as on screen); the export only
# makes the background white and takes away the chart's title, because the title
# goes in the image header instead.

# space the chart's title took at the top (title size + gap); taken off the top
# margin when the title is removed
TITLE_SPACE = 40
MIN_TOP_MARGIN = 10


# ==================== EXPORT IMAGE SETTINGS ====================
# Every download is drawn at the same size on every device (phone, laptop, big
# screen), then doubled for sharpness. A page can give a chart its own height
# (export_height) when it needs more room, e.g. a long list.

EXPORT_WIDTH  = 1100
EXPORT_HEIGHT = 650     # default height
EXPORT_SCALE  = 2       # 2 x 1100 = 2200 px wide image, sharp for slides and reports

# longest part of the file name taken from the chart title
FILENAME_TITLE_CHARS = 60


# ==================== HELPERS ====================

def _export_layout(node, top_margin=None):
  """Copy of the chart's layout with a white background and no title.
  top_margin: set the top margin to this; otherwise the title's space is taken off."""
  layout = dict(node.layout)
  had_title = False
  try:
    had_title = bool(node.layout.title.text)
  except Exception:
    pass
  layout['title'] = {'text': ''}
  # a title the page drew as a 2-line note on a narrow card ('wrapped_title') goes too:
  # the download banner already shows the title
  try:
    anns = [a for a in (node.layout.annotations or []) if getattr(a, 'name', None) != 'wrapped_title']
    layout['annotations'] = anns
  except Exception:
    pass
  layout['paper_bgcolor'] = 'white'
  layout['plot_bgcolor'] = 'white'
  try:
    margin = dict(node.layout.margin)
  except Exception:
    margin = {}
  t = margin.get('t')
  if top_margin is not None:
    margin['t'] = top_margin
  elif had_title:
    margin['t'] = max(MIN_TOP_MARGIN, (t if t is not None else 80) - TITLE_SPACE)
  layout['margin'] = margin
  return layout


def _clean(text):
  """Keep only letters, digits, spaces and . _ - (safe on every computer)."""
  out = ''.join(c if (c.isalnum() or c in ' ._-') else ' ' for c in (text or ''))
  return ' '.join(out.split())


def _short(text, limit):
  """Cut at a word boundary so the file name stays readable."""
  text = _clean(text)
  if len(text) <= limit:
    return text
  cut = text[:limit].rsplit(' ', 1)[0]
  return cut or text[:limit]


def make_filename(page_name, chart_title, chart_key):
  """e.g. 'Capital Explorer - Who provides capital - 2026-12-21.png'"""
  from datetime import date
  parts = [_clean(page_name), _short(chart_title, FILENAME_TITLE_CHARS) or _clean(chart_key),
           date.today().isoformat()]
  return ' - '.join(p for p in parts if p) + '.png'


# ==================== CORE EXPORT FUNCTION ====================

def download_chart(plot_component, chart_key, active_filters, server_callable,
                   button=None, chart_title=None, chart_subtitle=None, view=None,
                   project_note=None, page_name=None, top_margin=None,
                   export_height=None, footnote=None, currency=True,
                   layout_changes=None):
  """
  Capture any anvil.Plot component as a decorated PNG and download it.

  Args:
    plot_component:  anvil.Plot instance (e.g. self.box_plot)
    chart_key:       string key identifying the chart (e.g. 'box_plot')
    active_filters:  dict of human-readable filter values for the export annotation
    server_callable: name of the server function to call (e.g. 'export_capital_chart')
    button:          optional Button — shows "Downloading..." while it works
    chart_title:     optional title for the image. If not given, the title is read
                     from the chart itself (older pages).
    chart_subtitle:  optional smaller line under the title (e.g. the chart's own title)
    view:            optional view name (e.g. 'By dollar amount'), shown as a pill
    project_note:    optional line such as 'Based on 42 of 86 projects in the pilot dataset'
    page_name:       optional page name for the file name. Without it the file is
                     named the old way (<chart_key>_export.png).
    top_margin:      optional top margin for the downloaded chart (e.g. 16 for charts
                     with nothing above the plot once the title is gone)
    export_height:   optional height for this chart's download (default EXPORT_HEIGHT)
    footnote:        optional grey note under the chart in the image
    currency:        False leaves 'All amounts in CAD' out of the image
    layout_changes:  optional dict of layout settings for the download only
                     (e.g. {'uniformtext': {'minsize': 9, 'mode': 'hide'}})

  Only the chart picture and these labels go to the server: no survey rows.
  """
  original_text = None
  if button:
    original_text  = button.text
    button.enabled = False
    button.text    = "Downloading..."

  try:
    node = get_dom_node(plot_component)

    if not chart_title:
      try:
        chart_title = node.layout.title.text or ''
      except Exception:
        chart_title = ''

    layout = _export_layout(node, top_margin)
    if layout_changes:
      layout.update(layout_changes)
    figure = {'data': node.data, 'layout': layout}
    config = {'format': 'png', 'width': EXPORT_WIDTH,
              'height': export_height or EXPORT_HEIGHT, 'scale': EXPORT_SCALE}

    img_data_url = await_promise(window.Plotly.toImage(figure, config))
    img_b64 = img_data_url.split(',')[1]   # strip 'data:image/png;base64,'

    # the extras only go to the server when a page uses them, so older pages and
    # their server functions keep working unchanged
    extras = {}
    if chart_subtitle and chart_subtitle.strip() != (chart_title or '').strip():
      extras['chart_subtitle'] = chart_subtitle
    if view:
      extras['view'] = view
    if project_note:
      extras['project_note'] = project_note
    if page_name:
      extras['filename'] = make_filename(page_name, chart_title, chart_key)
    if footnote:
      extras['footnote'] = footnote
    if not currency:
      extras['currency'] = False

    # call_s = silent call, no Anvil loading spinner
    media = anvil.server.call_s(server_callable, chart_key, img_b64, active_filters,
                                chart_title, **extras)
    anvil.download(media)

  except Exception as e:
    print(f"Chart download failed ({chart_key}): {e}")
    Notification("Sorry, the download didn't work. Please try again.", style="warning").show()

  finally:
    # always give the button back, even if the export failed
    if button:
      button.text    = original_text
      button.enabled = True