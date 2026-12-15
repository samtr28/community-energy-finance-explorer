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
            chart_title='My chart',      # optional — used when the title is hidden on screen
        )
"""

import anvil.server
from anvil import Notification
from anvil.js import window, get_dom_node, await_promise


# ==================== EXPORT APPEARANCE ====================
# Applied to the figure at export time only — never affects the displayed chart.
# Brand colours: navy text, light navy grid lines, white background.

EXPORT_TEMPLATE = {
  'paper_bgcolor':    'white',
  'plot_bgcolor':     'white',
  'font.family':      'Arial, sans-serif',
  'font.size':        14,
  'font.color':       '#182C56',   # navy
  'title.text':       '',          # the title goes in the image banner instead
  'xaxis.gridcolor':  '#D1D5DD',   # navy lightest 2
  'xaxis.linecolor':  '#A3ABBB',   # navy lightest 1
  'yaxis.gridcolor':  '#D1D5DD',
  'yaxis.linecolor':  '#A3ABBB',
  'margin.t':         10,
}


# ==================== EXPORT IMAGE SETTINGS ====================
# scale=2 gives a 2400 x 1400 px image, sharp enough for slides and reports.

EXPORT_CONFIG = {
  'format': 'png',
  'width':  1200,
  'height': 700,
  'scale':  2,
}


# ==================== CORE EXPORT FUNCTION ====================

def download_chart(plot_component, chart_key, active_filters, server_callable,
                   button=None, chart_title=None):
  """
  Capture any anvil.Plot component as a decorated PNG and download it.

  Args:
    plot_component:  anvil.Plot instance (e.g. self.box_plot)
    chart_key:       string key identifying the chart (e.g. 'box_plot')
    active_filters:  dict of human-readable filter values for the export annotation
    server_callable: name of the server function to call (e.g. 'export_capital_chart')
    button:          optional Button — shows "Downloading..." while it works
    chart_title:     optional title for the image banner. If not given, the title is
                     read from the chart itself (older pages).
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

    export_layout = dict(node.layout)       # copy current layout
    export_layout.update(EXPORT_TEMPLATE)   # overlay export styling
    export_layout['title'] = {'text': ''}

    figure = {'data': node.data, 'layout': export_layout}

    img_data_url = await_promise(window.Plotly.toImage(figure, EXPORT_CONFIG))
    img_b64 = img_data_url.split(',')[1]   # strip 'data:image/png;base64,'

    # call_s = silent call, no Anvil loading spinner
    media = anvil.server.call_s(server_callable, chart_key, img_b64, active_filters, chart_title)
    anvil.download(media)

  except Exception as e:
    print(f"Chart download failed ({chart_key}): {e}")
    Notification("Sorry, the download didn't work. Please try again.", style="warning").show()

  finally:
    # always give the button back, even if the export failed
    if button:
      button.text    = original_text
      button.enabled = True