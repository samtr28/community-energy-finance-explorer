"""
Overview.py — Server module for the Overview page
==================================================
Structure:
  1. Imports
  2. Constants & static data       — provinces, geojson
  3. Main callable                 — get_all_overview_data()
  4. Chart creation functions      — one per chart

Display template is applied centrally in get_all_overview_data() via
apply_display_template() from Export_Utils. The province map handles its
own template + post-template override internally (see comment in
create_province_map_internal).
"""

import anvil.files
from anvil.files import data_files
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables
import anvil.server
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import plotly.express as px
import json
import textwrap
import urllib.request

from .Global_Server_Functions import get_data
from .Export_Utils import apply_display_template, export_figure_from_bytes
from .Export_Utils import apply_display_template, export_figure_from_bytes
from .config import (
COLOUR_MAPPING, gradient_palette, dunsparce_colors,
FONT_FAMILY, FONT_SIZE, FONT_COLOR,
)


# ==================== CONSTANTS ====================

ALL_PROVINCES = [
  "British Columbia", "Alberta", "Saskatchewan", "Manitoba", "Ontario",
  "Quebec", "New Brunswick", "Nova Scotia", "Prince Edward Island",
  "Newfoundland and Labrador", "Yukon Territory", "Northwest Territories", "Nunavut",
]

PROVINCE_CENTROIDS = {
  "British Columbia":          (54.0, -125.0),
  "Alberta":                   (54.5, -115.0),
  "Saskatchewan":              (54.0, -106.0),
  "Manitoba":                  (54.5,  -98.0),
  "Ontario":                   (50.0,  -86.0),
  "Quebec":                    (52.5,  -72.0),
  "New Brunswick":             (46.5,  -66.5),
  "Nova Scotia":               (45.0,  -63.0),
  "Prince Edward Island":      (46.5,  -63.0),
  "Newfoundland and Labrador": (53.5,  -60.0),
  "Yukon Territory":           (63.0, -135.0),
  "Northwest Territories":     (65.0, -120.0),
  "Nunavut":                   (70.0,  -90.0),
}

PROVINCE_FIX = {"Yukon": "Yukon Territory"}

# Map colours (brand teal range, light to dark) and styling
MAP_PALETTE   = ["#CFEFF1", "#9FDFE3", "#6FCFD5", "#3FBFC7", "#0FAFB9", "#0A7A83", "#045259"]
MAP_SCALE     = [[i / (len(MAP_PALETTE) - 1), c] for i, c in enumerate(MAP_PALETTE)]
MAP_NO_DATA   = "#e0e0e0"   # provinces with no projects (the original grey)
MAP_BORDER    = "black"     # province outlines (the original)
MAP_BORDER_W  = 0.5         # outline thickness (the original)
MAP_NAVY      = "#182C56"   # label colour on light shades
MAP_DARK_FROM = 0.8         # colour position where labels switch to white
MAP_LABEL_SIZE = 16         # province count labels (matches body text)

# Load geojson once at module level — it never changes
_GEOJSON_URL = "https://raw.githubusercontent.com/codeforgermany/click_that_hood/main/public/data/canada.geojson"
with urllib.request.urlopen(_GEOJSON_URL) as response:
  CANADA_GEO = json.load(response)


# ==================== MAIN CALLABLE ====================

@anvil.server.callable
def get_all_overview_data():
  """
  Single server call returning summary stats and all overview charts.
  Data is loaded once and shared across all chart builders.
  """
  df = get_data()

  return {
    'summary': {
      'total_cost':  df['total_cost'].sum(),
      'project_num': df['num_projects_response'].sum(),
    },
    # Province map applies its own template internally because it requires
    # post-template overrides for title positioning and margins.
    'province_map':      create_province_map_internal(df),
    #'mechanism_compare': apply_display_template(create_mechanism_compare_internal(df)),
  }


# ==================== CHART CREATION ====================

def create_province_map_internal(df):
  """
  Choropleth: project count per province (log-scaled colour, brand teal range).
  Provinces with no data shown in light grey.
  Number labels on coloured provinces: navy on light shades, white on dark
  shades, each with a contrasting halo for legibility.

  Applies apply_display_template internally and then force-overrides title
  positioning and margins. This is needed because the template's title
  settings interfere with the geo layout.
  """
  df = df.copy()
  df["province_geo"] = df["province"].replace(PROVINCE_FIX)

  province_counts = (
    df.groupby("province_geo")["num_projects_response"].sum()
      .reindex(ALL_PROVINCES, fill_value=0)
      .reset_index(name="projects")
  )
  province_counts.columns = ["province", "projects"]
  province_counts["projects_log"] = np.log1p(province_counts["projects"])
  province_counts["lat"] = province_counts["province"].map(lambda p: PROVINCE_CENTROIDS[p][0])
  province_counts["lon"] = province_counts["province"].map(lambda p: PROVINCE_CENTROIDS[p][1])

  has_data = province_counts[province_counts["projects"] >  0].copy()
  no_data  = province_counts[province_counts["projects"] == 0]

  # Colour position of each province (0 = lightest, 1 = darkest). zmin=0 below
  # means a province with 1 project is already a visible teal, not the palest.
  zmax = float(has_data["projects_log"].max()) if len(has_data) else 1.0
  has_data["norm"] = has_data["projects_log"] / zmax if zmax else 0.0
  light = has_data[has_data["norm"] <  MAP_DARK_FROM]   # navy labels
  dark  = has_data[has_data["norm"] >= MAP_DARK_FROM]   # white labels

  fig = go.Figure()

  # Layer 1 - "no data" provinces
  fig.add_trace(go.Choropleth(
    geojson=CANADA_GEO,
    locations=no_data["province"],
    z=[0] * len(no_data),
    featureidkey="properties.name",
    colorscale=[[0, MAP_NO_DATA], [1, MAP_NO_DATA]],
    showscale=False,
    marker_line_color=MAP_BORDER, marker_line_width=MAP_BORDER_W,
    hovertemplate="<b>%{location}</b><br>No projects<extra></extra>",
  ))

  # Layer 2 - provinces with projects, brand teal range
  fig.add_trace(go.Choropleth(
    geojson=CANADA_GEO,
    locations=has_data["province"],
    z=has_data["projects_log"],
    zmin=0, zmax=zmax,
    customdata=has_data["projects"],
    featureidkey="properties.name",
    colorscale=MAP_SCALE,
    showscale=False,
    marker_line_color=MAP_BORDER, marker_line_width=MAP_BORDER_W,
    hovertemplate="<b>%{location}</b><br>%{customdata} projects<extra></extra>",
  ))

  # Layers 3 and 4 - count labels: halo first, then the text on top
  def add_labels(d, text_color, halo_color):
    if d.empty:
      return
    halo_offset = 0.08
    for dlat, dlon in [(halo_offset, 0), (-halo_offset, 0), (0, halo_offset), (0, -halo_offset)]:
      fig.add_trace(go.Scattergeo(
        lon=d["lon"] + dlon, lat=d["lat"] + dlat,
        text=d["projects"].astype(int).astype(str),
        mode="text",
        textfont=dict(family=FONT_FAMILY, size=16, color=halo_color, weight="bold"),
        hoverinfo="skip", showlegend=False,
      ))
    fig.add_trace(go.Scattergeo(
      lon=d["lon"], lat=d["lat"],
      text=d["projects"].astype(int).astype(str),
      mode="text",
      textfont=dict(family=FONT_FAMILY, size=16, color=text_color, weight="bold"),
      hoverinfo="skip", showlegend=False,
    ))

  add_labels(light, MAP_NAVY,  "white")
  add_labels(dark,  "white",   MAP_NAVY)

  fig.update_geos(
    fitbounds="geojson",
    visible=False,
    bgcolor="rgba(0,0,0,0)",
  )

  # Apply the template, then force-override title and margins
  fig = apply_display_template(fig)
  fig.update_layout(
    margin=dict(l=0, r=0, t=0, b=0),
    hoverlabel=dict(bgcolor=MAP_NAVY, font=dict(family=FONT_FAMILY, size=FONT_SIZE, color="white")),
    title=dict(
      text="Projects by province",
      y=0.98, yanchor="top",
      pad=dict(t=0, b=0),
      automargin=False,
    ),
  )
  return fig


# ==================== EXPORT CALLABLE ====================

@anvil.server.callable
def export_overview_chart(chart_key, img_b64, active_filters, chart_title=''):
  return export_figure_from_bytes(
    img_b64,
    active_filters,
    filename=f'{chart_key}_export.png',
    chart_title=chart_title,
  )