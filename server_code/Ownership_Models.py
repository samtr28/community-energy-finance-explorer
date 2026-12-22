"""
Ownership.py — Server module for the Ownership page
====================================================
Charts
------
ownership_treemap        : Dollar value of ownership by type — (owner % × project cost).
scale_pies               : Same dollar-value calc broken down by project scale.
indigenous_pie           : Count of survey responses at each level of Indigenous ownership.
ownership_boxplot        : Spread of ownership % by owner category.
ownership_tiers_hist.    : Count of owner entries per stake bracket, per category.
lollipop_chart (key)     : Governance bottlenecks, split by single vs multiple ownership.
all_financing_heatmap    : Count of responses where owner category + financing co-occur.
collaboration_heatmap    : How often owner categories co-occur on multi-owner projects.
single_owner_breakdown   : Single-owner projects by category, stacked by owner type.
multi_owner_semicircles  : Grid of donuts, one per shared-ownership project (key name kept).

Look and feel updated 2026-12-21: brand colours per owner category (config.py
CATEGORY_COLOUR_SCHEME), text colour chosen per slice/tile, treemap hides labels too small
to read, scale pies match the Capital Explorer pies, stake sizes are horizontal stacked bars,
the single-owner chart is the original stacked bar (brand colours by size),
stake sizes are "own it or share it" bars with a sentence per category, the co-occurrence
charts are heatmaps in owner category colours with totals in the margins (views: projects /
% of category), with each category's top 3 in bold. No chart sets its own height: every
card's height is set in the designer (plot_height); charts fit whatever height they get.

Key fixes vs previous version
------------------------------
1. apply_filters          — project_scale normalised with .astype(str).str.strip() before
                            any comparison, fixing Mega rows being silently dropped from
                            df_owners_filtered due to Categorical dtype mismatch.
2. process_owners_data    — project_scale explicitly cast to stripped string when building
                            the flat owners frame, so dtype is consistent with the filter.
3. create_ownership_treemap_internal
                          — CATEGORY_COLOUR_SCHEME['Other'] direct key access replaced with
                            a safe .get() fallback so projects with owner_category='Other'
                            (e.g. record 105 Columbia Basin Trust) no longer crash the chart.
4. create_multi_owner_semicircles_internal
                          — Threshold restored to sum > 90 (lenient) from the too-strict
                            95–105 range that was silently dropping valid projects.
                          — Simple (o.get('owner_percent') or 0) check reinstated instead of
                            pd.to_numeric which was filtering out valid numeric values.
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
import textwrap
import math
from itertools import combinations
from plotly.subplots import make_subplots

from .config import (
COLOUR_MAPPING, gradient_palette, dunsparce_colors,
FONT_FAMILY, FONT_SIZE, FONT_COLOR,
TITLE_FONT_FAMILY, TITLE_SIZE, TITLE_PAD_B,   # ← add these
get_owner_type_colors_categorical, CATEGORY_COLOUR_SCHEME, CATEGORY_ORDER_OWNERS,
)
from .Global_Server_Functions import get_data
from .Export_Utils import apply_display_template, export_figure_from_bytes
from .Filtering import apply_privacy, blank_result


# ==================== UTILITY FUNCTIONS ====================

def _wrap_label(text, width=16):
  """Wrap a name at spaces and after slashes only, never inside a word:
  'Not-for-profit organization/society' -> 'Not-for-profit<br>organization/<br>society'."""
  pieces = []
  for word in str(text).split():
    parts = word.split('/')
    for k, p in enumerate(parts):
      pieces.append((p + '/' if k < len(parts) - 1 else p, k < len(parts) - 1))
  lines, line, glue = [], '', ''
  for piece, ends_slash in pieces:
    candidate = line + glue + piece if line else piece
    if line and len(candidate) > width:
      lines.append(line)
      line = piece
    else:
      line = candidate
    glue = '' if ends_slash else ' '
  if line:
    lines.append(line)
  return '<br>'.join(lines)


def wrap_text(text, width=15):
  return '<br>'.join(textwrap.wrap(str(text), width=width))


def get_contrast_color(hex_color):
  if not hex_color or not hex_color.startswith('#'):
    return 'white'
  hex_color = hex_color.lstrip('#')
  r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
  return 'black' if (0.299 * r + 0.587 * g + 0.114 * b) / 255 > 0.5 else 'white'


def _owner_type_category_pairs(df_owners):
  return list(
    df_owners[['owner_type', 'owner_category']]
      .drop_duplicates()
      .itertuples(index=False, name=None)
  )

# Safe colour fallback used throughout — avoids KeyError when owner_category
# values arrive that aren't defined in CATEGORY_COLOUR_SCHEME (e.g. 'Other').
_FALLBACK_SCHEME = {'base': '#808080', 'shades': ['#808080']}


def _cat_colour(cat):
  """The colour for an owner category as a whole: its brand colour ('base' in
  config.CATEGORY_COLOUR_SCHEME, e.g. Indigenous = yellow #F5AA1C). Never raises KeyError."""
  scheme = CATEGORY_COLOUR_SCHEME.get(cat) or _FALLBACK_SCHEME
  tints = scheme.get('tints') or []
  return scheme.get('base') or (tints[0] if tints else '#808080')


# ==================== LOOK AND FEEL HELPERS (2026-12-21) ====================

LIGHT_TEXT = '#FFFFFF'
NEUTRAL_CELL = '#F3F5F7'          # Supporting Neutral 2: empty heatmap cells
HEAT_SCALE = [                    # brand "low to high" teal scale
  [0.0, '#CFEFF1'], [0.2, '#9FDFE3'], [0.4, '#6FCFD5'], [0.6, '#3FBFC7'],
  [0.8, '#0FAFB9'], [1.0, '#0A7A83'],
]


def text_on(hex_colour):
  """Dark navy text on light colours, white on dark ones."""
  try:
    h = hex_colour.lstrip('#')
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return FONT_COLOR if (0.299 * r + 0.587 * g + 0.114 * b) / 255 > 0.55 else LIGHT_TEXT
  except Exception:
    return LIGHT_TEXT


def _heat_colour(frac):
  """The colour HEAT_SCALE gives a value at `frac` (0-1), for picking the number's colour."""
  frac = max(0.0, min(1.0, frac))
  for (f0, c0), (f1, c1) in zip(HEAT_SCALE, HEAT_SCALE[1:]):
    if frac <= f1:
      t = 0 if f1 == f0 else (frac - f0) / (f1 - f0)
      a = [int(c0[i:i+2], 16) for i in (1, 3, 5)]
      b = [int(c1[i:i+2], 16) for i in (1, 3, 5)]
      return '#' + ''.join(f'{int(x + (y - x) * t):02x}' for x, y in zip(a, b))
  return HEAT_SCALE[-1][1]


def _colours_by_size(df, value_col):
  """Owner-type colours in order of size inside each category: the biggest type gets the
  brand colour, then each smaller type a lighter tint (config.py). The darkest tint is
  kept for the category itself. More types than tints: the lightest one repeats.
  df: rows with owner_type, owner_category and value_col."""
  out = {}
  for cat, part in df.groupby('owner_category'):
    order = (part.groupby('owner_type')[value_col].sum()
             .sort_values(ascending=False).index.tolist())
    scheme = CATEGORY_COLOUR_SCHEME.get(cat) or CATEGORY_COLOUR_SCHEME.get('Other / Unknown') or {}
    tints = scheme.get('tints') or [scheme.get('base', '#9A928C')]
    type_tints = [tints[k] for k in (1, 0, 2, 3, 4) if k < len(tints)] or tints   # brand, dark, lighter
    for k, t in enumerate(order):
      out[t] = type_tints[min(k, len(type_tints) - 1)]
  return out


def _category_legend(fig, cats):
  """One legend entry per owner category, in its brand colour, under the chart."""
  for cat in cats:
    fig.add_trace(go.Scatter(
      x=[None], y=[None], mode='markers',
      marker=dict(size=12, color=_cat_colour(cat), symbol='square'),
      name=cat, showlegend=True, hoverinfo='skip',
    ))


def _column_name(cat):
  """Owner category name for a narrow column: one word per line, and a hyphenated word
  breaks after its hyphen ('Community-based' -> 'Community-<br>based')."""
  words = []
  for w in str(cat).split():
    words.append(w.replace('-', '-<br>') if len(w) > 10 else w)
  return '<br>'.join(words)


def _co_occurrence_heatmap(pairs_df, row_col, row_title_width, title, hover_noun):
  """
  Heatmap in owner category colours, with totals in the margins.
    - rows = row_col values (financing mechanism / objective), most common first;
      columns = owner categories, named across the top.
    - each column is shaded in its own category's colours (light = few, dark = many);
      empty cells are light grey. The number (or %) is written in each cell.
    - top margin: a bar per category = survey responses of that category in the chart;
      right margin: a grey bar per row = responses that reported that mechanism / objective.
    - cells show the % of that owner category's responses (no view buttons: leave the
      card's views property empty). The hover adds the count, e.g. "1 of 4 responses (25%)".
  Counts are survey responses (record_id), so a portfolio reported once counts once.
  Columns sit at numeric x positions 0, 1, 2 … named with tick text: a heatmap on a
  category axis puts its coloured cells in the wrong column when there's one trace per column.
    - the top 3 cells of each column are bold (ties included).
  layout.meta: margin_t / margin_b = margins re-applied after apply_display_template (which
  resets the top margin), so the title and the column names never overlap.
  The height comes from the card's plot_height in the designer; rows share it evenly.
  """
  TOP_PX, MARGIN_T = 64, 78         # top margin bars + values / title + column names above them
  MARGIN_GREY = '#A3ABBB'
  noun = hover_noun or 'responses'

  count_data = (
    pairs_df.groupby(['owner_category', row_col])['record_id']
      .nunique().reset_index(name='count')
  )
  present = list(count_data['owner_category'].unique())
  owner_order = [c for c in CATEGORY_ORDER_OWNERS + ['Other'] if c in present]
  owner_order += [c for c in present if c not in owner_order]
  row_order = (pairs_df.groupby(row_col)['record_id'].nunique()
               .sort_values(ascending=False).index.tolist())
  # row names wrap at spaces and after slashes, up to 3 lines, never cut off
  row_labels = [_wrap_label(r, row_title_width) for r in row_order]
  most_lines = max((l.count('<br>') + 1 for l in row_labels), default=1)
  ROW_PX = {1: 32, 2: 40}.get(most_lines, 52)
  pivot = (count_data.pivot_table(index=row_col, columns='owner_category', values='count', fill_value=0)
           .reindex(index=row_order, columns=owner_order, fill_value=0))
  cat_total = pairs_df.groupby('owner_category')['record_id'].nunique().reindex(owner_order, fill_value=0)
  row_total = pairs_df.groupby(row_col)['record_id'].nunique().reindex(row_order, fill_value=0)
  n_rows, n_cols = len(row_order), len(owner_order)
  xs = list(range(n_cols))

  top_share = TOP_PX / (TOP_PX + ROW_PX * n_rows)
  fig = make_subplots(rows=2, cols=2, shared_xaxes=True, shared_yaxes=True,
                      column_widths=[0.85, 0.15], row_heights=[top_share, 1 - top_share],
                      horizontal_spacing=0.015, vertical_spacing=0.01)

  def _mix(hex_a, hex_b, t):                 # t=0 -> a, t=1 -> b
    a = [int(hex_a[k:k + 2], 16) for k in (1, 3, 5)]
    b = [int(hex_b[k:k + 2], 16) for k in (1, 3, 5)]
    return '#' + ''.join(f'{round(x + (y - x) * t):02x}' for x, y in zip(a, b))

  def scale_for(cat):
    """0% = grey; then from almost white to very dark in the category's family, over
    0-100% of its responses. The extra light and extra dark ends widen the range, so
    e.g. 9% and 36% look clearly different."""
    tints = (CATEGORY_COLOUR_SCHEME.get(cat) or {}).get('tints') or [_cat_colour(cat)]
    light_to_dark = ([_mix(tints[-1], '#FFFFFF', 0.55)] + list(reversed(tints))
                     + [_mix(tints[0], '#000000', 0.35)])
    steps = [[0.0, NEUTRAL_CELL]]
    for k, colour in enumerate(light_to_dark):
      steps.append([max(0.0001, k / (len(light_to_dark) - 1)), colour])
    return steps

  # rank of each cell in its column (1 = most common; ties share a rank, so a column can
  # mark more than 3 cells when there are ties). Only ranks 1-3 are marked.
  rank = {}
  for cat in owner_order:
    col = pivot[cat]
    for r in row_order:
      if col[r] > 0:
        rank[(cat, r)] = 1 + int((col > col[r]).sum())

  for i, cat in enumerate(owner_order):
      counts = [int(pivot.loc[r, cat]) for r in row_order]
      denom = int(cat_total[cat]) or 1
      shares = [c / denom for c in counts]
      z = [[s] for s in shares]
      text = [[(f'<b>{s:.0%}</b>' if rank.get((cat, r), 9) <= 3 else f'{s:.0%}') if c else '']
              for r, s, c in zip(row_order, shares, counts)]
      custom = [[c, f'{s:.0%}', denom] for c, s in zip(counts, shares)]
      fig.add_trace(go.Heatmap(
        z=z, x0=i, dx=1, y=row_labels, text=text, texttemplate='%{text}',
        textfont=dict(family=FONT_FAMILY, size=FONT_SIZE),
        customdata=[[row] for row in custom],
        hovertemplate=('<b>%{y}</b><br>' + cat + ': %{customdata[0]} of %{customdata[2]} '
                       + noun + ' (%{customdata[1]})<extra></extra>'),
        colorscale=scale_for(cat), zmin=0, zmax=1, showscale=False, xgap=3, ygap=3,
      ), row=2, col=1)

  margin_b = 10

  # top margin: responses per owner category (always shown)
  fig.add_trace(go.Bar(
    x=xs, y=list(cat_total.values), marker_color=[_cat_colour(c) for c in owner_order],
    text=[f'{int(v)}' for v in cat_total.values], textposition='outside', cliponaxis=False,
    textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR), width=0.35,
    customdata=owner_order,
    hovertemplate='<b>%{customdata}</b><br>%{y} ' + noun + '<extra></extra>', showlegend=False,
  ), row=1, col=1)
  # right margin: responses per row (always shown)
  fig.add_trace(go.Bar(
    y=row_labels, x=list(row_total.values), orientation='h', marker_color=MARGIN_GREY,
    text=[f'{int(v)}' for v in row_total.values], textposition='outside', cliponaxis=False,
    textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR), width=0.5,
    hovertemplate='<b>%{y}</b><br>%{x} ' + noun + ' in all<extra></extra>', showlegend=False,
  ), row=2, col=2)
  # small grey header over the right margin
  fig.add_annotation(text=f'All<br>{noun}', xref='x4 domain', x=0, xanchor='left', align='left',
                     yref='paper', y=1 - top_share + 0.005, yanchor='bottom', showarrow=False,
                     font=dict(family=FONT_FAMILY, size=FONT_SIZE, color='#465578'))

  fig.update_layout(
    title=dict(text=title),
    plot_bgcolor='#FFFFFF',
    margin=dict(l=0, r=10, b=margin_b, t=MARGIN_T),
    font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR),
    meta={'margin_t': MARGIN_T, 'margin_b': margin_b},
  )
  # top bars: category names above them (wrapped), no axis lines
  fig.update_xaxes(row=1, col=1, side='top', showticklabels=True, tickangle=0, showgrid=False,
                   zeroline=False, fixedrange=True, range=[-0.5, n_cols - 0.5],
                   tickmode='array', tickvals=xs, ticktext=[_wrap_label(c, 16) for c in owner_order],
                   tickfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR))
  fig.update_yaxes(row=1, col=1, visible=False, fixedrange=True,
                   range=[0, max(cat_total.max(), 1) * 1.45])
  # heatmap: row names on the left, no column names (they are on the top bars)
  fig.update_xaxes(row=2, col=1, showticklabels=False, showgrid=False, zeroline=False,
                   fixedrange=True, range=[-0.5, n_cols - 0.5])
  fig.update_yaxes(row=2, col=1, autorange='reversed', showgrid=False, fixedrange=True,
                   automargin=True, type='category',
                   tickfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR))
  # right bars: no axes
  fig.update_xaxes(row=2, col=2, visible=False, fixedrange=True,
                   range=[0, max(row_total.max(), 1) * 1.6])
  fig.update_xaxes(row=1, col=2, visible=False)
  fig.update_yaxes(row=1, col=2, visible=False)
  return fig


def _top_three_chart(pairs_df, row_col, title, item_width=34):
  """
  "Top 3 per owner category": a small panel per owner category (2 per line, sized for a
  half-width card) listing its three most common mechanisms / objectives, as bars of the %
  of that category's survey responses
  that reported each one, in the category's colour, with the % at the end.
  """
  COLS, PANEL_PX, STEP = 2, 230, 1.5     # STEP = space between items (bar + 2-line name)
  cats = [c for c in CATEGORY_ORDER_OWNERS + ['Other'] if c in pairs_df['owner_category'].unique()]
  if not cats:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No data available'))
    return fig
  rows_n = math.ceil(len(cats) / COLS)
  fig = make_subplots(rows=rows_n, cols=COLS, subplot_titles=cats,
                      horizontal_spacing=0.06, vertical_spacing=0.28 / rows_n)
  for ann, cat in zip(fig.layout.annotations, cats):          # titles in the category colour
    ann.font = dict(family=FONT_FAMILY, size=FONT_SIZE, color=_cat_colour(cat))
    ann.text = f'<b>{cat}</b>'
    ann.x, ann.xanchor = ann.x - ((1 - 0.06 * (COLS - 1)) / COLS) / 2, 'left'
  BAR_W = 0.42
  for i, cat in enumerate(cats):
    part  = pairs_df[pairs_df['owner_category'] == cat]
    denom = part['record_id'].nunique() or 1
    top   = (part.groupby(row_col)['record_id'].nunique()
             .sort_values(ascending=False).head(3))
    shares = [v / denom * 100 for v in top.values]
    ys = [(2 - k) * STEP for k in range(len(shares))]   # first item at the top
    k_sub = i + 1
    xref = 'x' if k_sub == 1 else f'x{k_sub}'
    yref = 'y' if k_sub == 1 else f'y{k_sub}'
    fig.add_trace(go.Bar(
      y=ys, x=shares, orientation='h', marker_color=_cat_colour(cat), width=BAR_W,
      text=[f'{s:.0f}%' for s in shares], textposition='outside', cliponaxis=False,
      textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR),
      customdata=[[str(n), int(v)] for n, v in zip(top.index, top.values)],
      hovertemplate=('<b>%{customdata[0]}</b><br>%{x:.0f}% of ' + cat.lower()
                     + ' responses (%{customdata[1]})<extra></extra>'),
      showlegend=False,
    ), row=i // COLS + 1, col=i % COLS + 1)
    for y, name in zip(ys, top.index):                  # name above its bar
      lines = _wrap_label(name, item_width).split('<br>')     # whole words, up to 2 lines
      if len(lines) > 2:
        lines = [lines[0], (' '.join(lines[1:]))[:item_width - 1].rstrip() + '…']
      fig.add_annotation(text='<br>'.join(lines), align='left',
                         xref=xref, x=0, xanchor='left', yref=yref, y=y + BAR_W / 2,
                         yanchor='bottom', yshift=2, showarrow=False,
                         font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR))
  fig.update_xaxes(visible=False, range=[0, 120], fixedrange=True)
  fig.update_yaxes(visible=False, range=[-0.4, 2 * STEP + 1.2], fixedrange=True)
  fig.update_layout(title=dict(text=title, x=0, xanchor='left', yref='container', y=1,
                               yanchor='top', pad=dict(t=8)),
                    margin=dict(l=0, r=0, t=80, b=0),
                    )
  return fig


def _fit_name(name, chars, max_lines=2):
  """Wrap to lines of about `chars` characters, at most max_lines; longer is cut with '…'."""
  chars = max(6, int(chars))
  lines = textwrap.wrap(str(name), width=chars, break_long_words=False) or ['']
  if len(lines) > max_lines:
    rest = ' '.join(lines[max_lines - 1:])
    lines = lines[:max_lines - 1] + [rest[:max(1, chars - 1)].rstrip() + '…']
  return '<br>'.join(lines)


def fit_text(text, width):
  """One line if it fits in `width` characters, otherwise two (the hover has it all)."""
  lines = textwrap.wrap(str(text), width=width) or ['']
  if len(lines) > 2:
    lines = [lines[0], ' '.join(lines[1:])[:width - 1].rstrip() + '…']
  return '<br>'.join(lines)


# ==================== DATA PROCESSING ====================

def process_owners_data(df):
  """
  Explode the owners list into one row per owner entry.
  project_scale is cast to a plain stripped string so dtype is consistent
  regardless of whether the source column is Categorical or object.
  """
  rows = []
  for _, row in df.iterrows():
    owners = row.get('owners') or []
    for owner in owners:
      ps = row.get('project_scale')
      rows.append({
        'record_id':            row.get('record_id'),
        'owner_name':           owner.get('owner_name'),
        'owner_type':           owner.get('owner_type'),
        'owner_category':       owner.get('owner_category') or 'Other',
        'owner_percent':        owner.get('owner_percent'),
        'project_type':         row.get('project_type'),
        'project_name':         row.get('project_name'),
        'province':             row.get('province'),
        'project_scale':        str(ps).strip() if pd.notna(ps) else None,
        'stage':                row.get('stage'),
        'indigenous_ownership': row.get('indigenous_ownership'),
        'total_cost':           row.get('total_cost'),
      })
  return pd.DataFrame(rows)


# ==================== MAIN CALLABLE ====================

CHART_KEYS = [
  'ownership_treemap', 'scale_pies', 'ownership_boxplot',
  'ownership_tiers_histogram', 'all_financing_heatmap',
  'single_owner_breakdown', 'multi_owner_semicircles', 'objectives_heatmap',
]


@anvil.server.callable
def get_all_ownership_charts(**filters):
  """
  Single server call returning all chart figures plus the count summary
  (project_count, total_projects, no_results, anon_excluded).
  The privacy rule lives in Filtering.apply_privacy().

  The flat owners frame is built from the already-filtered projects, so a
  filter always keeps or drops whole projects (all of a project's owners).
  Each builder is wrapped individually so one failure doesn't silence the rest.
  """
  _, df_raw_filtered, summary = apply_privacy(get_data(), filters)

  if summary['no_results'] or df_raw_filtered.empty:
    return blank_result(CHART_KEYS, summary)

  df_owners_filtered = process_owners_data(df_raw_filtered)

  def _empty(msg='No data available for selected filters'):
    f = go.Figure()
    f.update_layout(title=dict(text=msg))
    return f

  # Build each chart individually so one exception doesn't kill all charts
  def _build(key, fn, fallback_df):
    if fallback_df.empty:
      return _empty()
    try:
      return fn()
    except Exception as e:
      import traceback
      print(f'[Ownership] ERROR in {key}:\n{traceback.format_exc()}')
      return _empty(f'Error building {key}')

  charts = {
    # ── Charts that use the flat owners frame ──
    'ownership_treemap':         _build('ownership_treemap',         lambda: create_ownership_treemap_internal(df_owners_filtered),         df_owners_filtered),
    'scale_pies':                _build('scale_pies',                lambda: create_ownership_scale_pies_internal(df_owners_filtered),      df_owners_filtered),
    #'indigenous_pie':            _build('indigenous_pie',            lambda: create_indigenous_ownership_stacked_internal(df_owners_filtered), df_owners_filtered),
    'ownership_boxplot':         _build('ownership_boxplot',         lambda: create_ownership_boxplot_internal(df_owners_filtered),          df_owners_filtered),
    'ownership_tiers_histogram': _build('ownership_tiers_histogram', lambda: create_ownership_tiers_histogram_internal(df_owners_filtered),  df_owners_filtered),
    # ── Charts that use the raw per-response frame ──
    #'bottleneck_chart':            _build('bottleneck_chart',            lambda: create_governance_bottlenecks_internal(df_raw_filtered),        df_raw_filtered),
    'all_financing_heatmap':     _build('all_financing_heatmap',     lambda: create_ownership_all_financing_heatmap_internal(df_raw_filtered), df_raw_filtered),
    #'collaboration_heatmap':     _build('collaboration_heatmap',     lambda: create_collaboration_heatmap_internal(df_raw_filtered),         df_raw_filtered),
    'single_owner_breakdown':    _build('single_owner_breakdown',    lambda: create_single_owner_breakdown_internal(df_raw_filtered),        df_raw_filtered),
    'multi_owner_semicircles':   _build('multi_owner_semicircles',   lambda: create_multi_owner_semicircles_internal(df_raw_filtered),       df_raw_filtered),
    'objectives_heatmap': _build('objectives_heatmap', lambda: create_ownership_objectives_heatmap_internal(df_raw_filtered), df_raw_filtered),
  }

  # Apply display template to all charts except semicircles, which uses a
  # mixed pie+scatter layout that apply_display_template breaks.
  result = {}
  for k, v in charts.items():
    if k == 'multi_owner_semicircles':
      result[k] = v   # no template — figure manages its own styling
    else:
      result[k] = apply_display_template(v)
      meta = result[k].layout.meta
      if isinstance(meta, dict):       # charts that need their own margins (see _co_occurrence_heatmap)
        if meta.get('margin_t') is not None:
          result[k].layout.margin.t = meta['margin_t']
        if meta.get('margin_b') is not None:
          result[k].layout.margin.b = meta['margin_b']
  result.update(summary)
  return result


# ==================== CHART CREATION ====================

def create_ownership_treemap_internal(df_owners):
  """
  Ownership value (owner % x project cost) by owner category > owner type.
  Brand colours per category (config.CATEGORY_COLOUR_SCHEME); text dark or white to suit
  each tile. Labels too small to read are hidden (they stay in the hover, and the page
  lists them under the chart in downloads).
  """
  HIDE_BELOW = 0.015        # tiles under 1.5% of the total show no label (hover has it;
                            # downloads list them under the chart). Others shrink to fit.
  df_val = df_owners.copy()
  df_val['owner_percent'] = pd.to_numeric(df_val['owner_percent'], errors='coerce')
  df_val['total_cost']    = pd.to_numeric(df_val['total_cost'],    errors='coerce')
  df_val['ownership_value'] = (df_val['owner_percent'] / 100) * df_val['total_cost']
  df_val = df_val.dropna(subset=['ownership_value'])

  if df_val.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No ownership value data available'))
    return fig

  value_data   = df_val.groupby(['owner_type', 'owner_category'], as_index=False)['ownership_value'].sum()
  value_data   = value_data.sort_values('ownership_value', ascending=False)
  owner_colors = _colours_by_size(value_data, 'ownership_value')   # biggest = brand colour
  cat_totals   = value_data.groupby('owner_category')['ownership_value'].sum()
  grand_total  = cat_totals.sum() or 1
  cat_rank     = {c: i for i, c in enumerate(CATEGORY_ORDER_OWNERS)}

  ids_list, labels, parents, values, colors_list, templates = [], [], [], [], [], []

  # Category (root) nodes, in the standard category order
  for cat in sorted(cat_totals.index, key=lambda c: cat_rank.get(c, 99)):
    ids_list.append(f'cat::{cat}')
    # category header: name and its share of the total, in bold. Plotly draws a header from
    # the node's label (not its texttemplate), so the text goes in the label itself.
    labels.append(f'<b>{cat} · {cat_totals[cat] / grand_total:.0%}</b>')
    parents.append('')
    values.append(cat_totals[cat])
    colors_list.append(_cat_colour(cat))
    templates.append('%{label}')

  # Owner-type (leaf) nodes: name + share of the whole
  for _, row in value_data.iterrows():
    ids_list.append(f'type::{row["owner_category"]}::{row["owner_type"]}')
    labels.append(_wrap_label(row['owner_type'], 16))
    parents.append(f'cat::{row["owner_category"]}')
    values.append(row['ownership_value'])
    colors_list.append(owner_colors.get(row['owner_type'], '#9A928C'))
    templates.append('%{label}<br><b>%{percentRoot:.1%}</b>'
                     if row['ownership_value'] / grand_total >= HIDE_BELOW else '')

  fig = go.Figure(go.Treemap(
    ids=ids_list,
    labels=labels, parents=parents, values=values,
    branchvalues='total', sort=True,
    texttemplate=templates,
    textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=[text_on(c) for c in colors_list]),
    textposition='top left',
    hovertemplate='<b>%{label}</b><br>$%{value:,.0f} CAD<br>%{percentRoot:.1%} of all<extra></extra>',
    marker=dict(colors=colors_list, line=dict(width=2, color='white')),
    tiling=dict(pad=3),
    pathbar=dict(visible=False),
  ))
  fig.update_layout(
    title=dict(text='Ownership Value ($ CAD) by Owner Category in Canadian Community Energy Projects'),
    margin=dict(t=34, b=0, l=0, r=0),
    meta={'margin_t': 34},              # small gap under the title (kept after the template)
  )
  return fig


def create_ownership_scale_pies_internal(df_owners):
  """
  One pie per project scale: each slice = an owner type's share of the scale group's total
  ownership value (owner % x project cost). Same look as the Capital Explorer pies:
  three-line titles (name / cost range / number of projects), % labels on slices of 5% or
  more (dark or white to suit the slice), one legend entry per owner category under the pies.
  """
  MIN_LABEL = 0.05          # slices under 5% show no % label (still in the hover)
  PIE_GAP   = 0.015         # space between pies (share of the chart width)
  SCALE_ORDER = [
    'Micro (< $100K)', 'Small ($100K-$1M)', 'Medium ($1M-$5M)',
    'Large ($5M-$25M)', 'Very Large ($25M-$100M)', 'Mega (> $100M)'
  ]
  scales = [s for s in SCALE_ORDER if s in df_owners['project_scale'].values]
  if not scales:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No data available'))
    return fig

  all_val = df_owners.copy()
  all_val['ownership_value'] = (pd.to_numeric(all_val['owner_percent'], errors='coerce') / 100
                                * pd.to_numeric(all_val['total_cost'], errors='coerce'))
  owner_type_colors = _colours_by_size(all_val.dropna(subset=['ownership_value']), 'ownership_value')
  cats_present = [c for c in CATEGORY_ORDER_OWNERS + ['Other'] if c in df_owners['owner_category'].unique()]
  fig    = go.Figure()
  n_pies = len(scales)

  for i, scale in enumerate(scales):
    sub = df_owners[df_owners['project_scale'] == scale].copy()
    n   = sub['record_id'].nunique()
    sub['owner_percent'] = pd.to_numeric(sub['owner_percent'], errors='coerce')
    sub['total_cost']    = pd.to_numeric(sub['total_cost'],    errors='coerce')
    sub['ownership_value'] = (sub['owner_percent'] / 100) * sub['total_cost']

    grouped = sub.groupby(['owner_type', 'owner_category'], as_index=False)['ownership_value'].sum()
    grouped['cat_order'] = grouped['owner_category'].apply(
      lambda c: CATEGORY_ORDER_OWNERS.index(c) if c in CATEGORY_ORDER_OWNERS else 999
    )
    grouped = grouped.sort_values(['cat_order', 'ownership_value'], ascending=[True, False]).reset_index(drop=True)
    total   = grouped['ownership_value'].sum() or 1
    colours = [owner_type_colors.get(ot, '#9A928C') for ot in grouped['owner_type']]

    name, _, cost = scale.partition(' (')
    cost = cost.rstrip(')')
    fig.add_trace(go.Pie(
      labels=grouped['owner_type'],
      values=grouped['ownership_value'],
      customdata=grouped['owner_category'],
      domain=dict(x=[i / n_pies + PIE_GAP / 2, (i + 1) / n_pies - PIE_GAP / 2], y=[0.0, 1.0]),
      title=dict(
        text=f'<b>{name}</b><br>{cost}<br>{n} project{"s" if n != 1 else ""}',
        position='top center',
        font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR),
      ),
      marker=dict(colors=colours, line=dict(color='white', width=1.5)),
      texttemplate=['%{percent:.0%}' if v / total >= MIN_LABEL else ''
                    for v in grouped['ownership_value']],
      textposition='inside',
      insidetextorientation='horizontal',
      textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=[text_on(c) for c in colours]),
      sort=False, direction='clockwise', rotation=90,
      hovertemplate='<b>%{label}</b><br>%{customdata}<br>$%{value:,.0f}<br>%{percent} of the value<extra></extra>',
      hoverlabel=dict(bgcolor='white', bordercolor='#D1D5DD',
                      font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
      showlegend=False,
    ))

  _category_legend(fig, cats_present)
  fig.update_layout(
    title=dict(text='Ownership Value By Owner Category And Project Scale'),
    showlegend=True,
    legend=dict(orientation='h', x=0.5, xanchor='center', y=-0.02, yanchor='top',
                itemclick=False, itemdoubleclick=False,
                font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
    xaxis=dict(visible=False), yaxis=dict(visible=False),
    margin=dict(t=34, b=50, l=0, r=0),
    meta={'margin_t': 34},            # small gap under the title (kept after the template)
  )
  return fig


def create_ownership_tiers_histogram_internal(df_owners):
  """
  "Fully owned or shared" (key name kept so the page needs no change). Counts PROJECTS
  (one per survey response, a portfolio counts once), like the heatmaps: for each owner
  category, its stake in a project = the % of all its owners in that project added up.
  One block per category: its name, a sentence, and one bar in two parts: projects the
  category fully owns (100%, brand colour) and projects where it shares (a light tint).
  The sentence says how it shares, with the stake ranges, e.g.
  "8 of 11 fully owned · 3 shared (1 majority, 2 minority)"; the stake ranges are in the hover.
  No legend: the sentence explains the bar.
  The height comes from the card's plot_height in the designer.
  """
  BLOCK_PX  = 78
  BAR_WIDTH = 0.34
  SHARE_TIERS = [('majority', 'majority owner', 'majority owners', '51–99%'),
                 ('equal',    'equal partner',  'equal partners',  '50%'),
                 ('minority', 'minority owner', 'minority owners', 'under 50%')]

  df_plot = df_owners.copy()
  df_plot['owner_percent'] = pd.to_numeric(df_plot['owner_percent'], errors='coerce')
  df_plot = df_plot[df_plot['owner_percent'] > 0]
  if df_plot.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No ownership data available'))
    return fig

  cats = [c for c in CATEGORY_ORDER_OWNERS + ['Other'] if c in df_plot['owner_category'].unique()]
  # category stake per project (two owners of the same category in one project add up)
  stakes = (df_plot.groupby(['record_id', 'owner_category'])['owner_percent'].sum()
                   .clip(upper=100).reset_index())
  stats = {}
  for c in cats:
    p = stakes[stakes['owner_category'] == c]['owner_percent']
    stats[c] = dict(total=len(p), full=int((p >= 100).sum()),
                    majority=int(((p > 50) & (p < 100)).sum()),
                    equal=int((p == 50).sum()), minority=int((p < 50).sum()))
  longest = max(s['total'] for s in stats.values()) or 1

  def sentence(s):
    """Short line: '8 of 11 fully owned · 3 shared (1 majority, 2 minority)'.
    The stake ranges are in the hover."""
    n, full = s['total'], s['full']
    shared = n - full
    if full == n:
      return f'All {n} projects fully owned' if n > 1 else '1 project, fully owned'
    how = ', '.join(f'{s[k]} {short}' for k, short in
                    (('majority', 'majority'), ('equal', 'equal'), ('minority', 'minority')) if s[k])
    if full == 0:
      return f'All {n} shared ({how})' if n > 1 else f'1 project, shared ({how})'
    return f'{full} of {n} fully owned · {shared} shared ({how})'

  n = len(cats)
  fig = go.Figure()
  for i, c in enumerate(cats):
    s = stats[c]
    y = n - 1 - i
    tints = (CATEGORY_COLOUR_SCHEME.get(c) or {}).get('tints') or [_cat_colour(c)]
    # bar: brand colour for "fully own", a light tint for "share"; the name uses the dark
    # shade so it stays readable on white (yellow text would be too faint)
    dark, light = _cat_colour(c), tints[min(3, len(tints) - 1)]
    name_colour = tints[0]
    shared = s['total'] - s['full']
    share_hover = '<br>'.join(f'{s[k]} {one if s[k] == 1 else many} ({rng})'
                              for k, one, many, rng in SHARE_TIERS if s[k])
    for value, colour, hover in ((s['full'], dark, f'{s["full"]} fully owned (100%)'),
                                 (shared, light, f'{shared} shared:<br>{share_hover}')):
      if value <= 0:
        continue
      fig.add_trace(go.Bar(
        y=[y], x=[value], orientation='h', width=BAR_WIDTH,
        marker=dict(color=colour, line=dict(color='white', width=2)),
        text=[str(value)], textposition='inside', insidetextanchor='middle', textangle=0,
        textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=text_on(colour)),
        hovertemplate=f'<b>{c}</b><br>{hover}<extra></extra>',
        hoverlabel=dict(bgcolor='white', bordercolor='#D1D5DD',
                        font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
        showlegend=False,
      ))
    fig.add_annotation(
      text=f'<b><span style="color:{name_colour}">{c}</span></b>   {sentence(s)}',
      xref='paper', x=0, xanchor='left', yref='y', y=y + BAR_WIDTH / 2, yanchor='bottom',
      yshift=4, showarrow=False, align='left',
      font=dict(family=FONT_FAMILY, size=FONT_SIZE, color='#465578'),
    )

  fig.update_xaxes(visible=False, range=[0, longest * 1.05], fixedrange=True)
  fig.update_yaxes(visible=False, range=[-0.5, n - 1 + 0.6], fixedrange=True)
  fig.update_layout(
    barmode='stack', showlegend=False,
    title=dict(text='Distribution of Ownership Stake Sizes by Ownership Type'),
    margin=dict(l=0, r=0, t=34, b=0),
    meta={'margin_t': 34},
  )
  return fig

def _build_ownership_financing_pairs(df, direct_only=True):
  pairs = []
  for _, row in df.iterrows():
    owners    = row.get('owners') or []
    financing = row.get('financing_mech') or []
    if not owners or not financing:
      continue
    total_cost = pd.to_numeric(row.get('total_cost'), errors='coerce') or 0
    rid        = row.get('record_id')

    cat_percents = {}
    for o in owners:
      cat = o.get('owner_category') or 'Unknown'
      pct = pd.to_numeric(o.get('owner_percent'), errors='coerce') or 0
      cat_percents[cat] = cat_percents.get(cat, 0) + pct

    if direct_only:
      fin_items = [f for f in financing
                   if f.get('parent') == 'Direct sources of capital' and f.get('category')]
    else:
      fin_items = [f for f in financing if f.get('category')]

    finance_cats = list({f.get('category') for f in fin_items})
    if not finance_cats:
      continue
    for oc, pct_sum in cat_percents.items():
      for fc in finance_cats:
        pairs.append({
          'record_id':    rid,
          'owner_category': oc,
          'finance_category': fc,
          'owner_dollar': (pct_sum / 100) * total_cost,
        })
  return pd.DataFrame(pairs) if pairs else pd.DataFrame()


def create_ownership_all_financing_heatmap_internal(df):
  """Heatmap: financing mechanism (rows) x owner category (columns), counted in projects.
  Look: _co_occurrence_heatmap (every row labelled, labels across the top, brand teal)."""
  pairs_df = _build_ownership_financing_pairs(df, direct_only=False)
  if pairs_df.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No ownership-financing data available'))
    return fig
  return _co_occurrence_heatmap(
    pairs_df, 'finance_category', 42,
    'Co-Occurrence of Owner Types and Financing Mechanisms', 'projects',
  )


def create_single_owner_breakdown_internal(df):
  """
    Stacked bar: single-owner projects by owner category, coloured by owner type.
    Wrapped owner-type label shown inside each segment when it fits.
    """
  rows = []
  for _, row in df.iterrows():
    owners = row.get('owners') or []
    if len(owners) != 1:
      continue
    o = owners[0]
    rows.append({
      'owner_category': o.get('owner_category') or 'Other',
      'owner_type':     o.get('owner_type') or 'Unknown',
    })

  if not rows:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No single-owner projects for selected filters'))
    return fig

  df_single  = pd.DataFrame(rows)
  counts     = df_single.groupby(['owner_category', 'owner_type']).size().reset_index(name='count')
  cat_order  = (
    counts.groupby('owner_category')['count'].sum()
      .sort_values(ascending=False).index.tolist()
  )
  # Inside each bar: the largest owner type at the bottom, then smaller ones above it,
  # and the colours go dark (bottom) to light (top) in the category's colour family.
  # Parts are stacked in the order they are added, so each bar is built biggest first.
  owner_type_colors = {}
  fig = go.Figure()
  for cat in cat_order:
    part = counts[counts['owner_category'] == cat].sort_values('count', ascending=False)
    tints = (CATEGORY_COLOUR_SCHEME.get(cat) or CATEGORY_COLOUR_SCHEME['Other']).get('tints')
    for k, (_, r) in enumerate(part.iterrows()):
      colour = tints[min(k, len(tints) - 1)]
      owner_type_colors[r['owner_type']] = colour
      fig.add_trace(go.Bar(x=[cat], y=[int(r['count'])], name=r['owner_type'],
                           marker=dict(color=colour, line=dict(color='white', width=1))))
  fig.update_layout(barmode='stack')
  fig.update_xaxes(title_text='', categoryorder='array', categoryarray=cat_order)
  tallest_bar = counts.groupby('owner_category')['count'].sum().max() or 1
  fig.update_yaxes(title_text='Projects', range=[0, tallest_bar * 1.02])   # no extra space above the bars

  # Owner-type name inside each part: always horizontal, 12px, dark on light colours and
  # white on dark ones. The START of every name always shows: names are wrapped at
  # LABEL_WRAP characters (long words are cut), then cut to the lines the part has room
  # for, ending in "…". The hover has the full name.
  # Room is worked out from CARD_PX = the card's plot_height in the designer (keep the two
  # the same): the bars get about CARD_PX - 110 px (title, axis labels). At most 4 lines.
  LABEL_SIZE, LABEL_WRAP, LINE_PX, CARD_PX = 12, 12, 17, 450
  tallest = counts.groupby('owner_category')['count'].sum().max() or 1
  px_per_project = (CARD_PX - 110) / tallest

  def fit_label(name, n_projects):
    # wrap at spaces, hyphens and after slashes; a word longer than a line is cut
    lines = textwrap.wrap(str(name).replace('/', '/ '), width=LABEL_WRAP,
                          break_long_words=False, break_on_hyphens=True)
    lines = [l.replace('/ ', '/').strip() for l in lines] or ['']
    lines = [l if len(l) <= LABEL_WRAP else l[:LABEL_WRAP - 1] + '…' for l in lines]
    room = max(1, min(4, int(n_projects * px_per_project // LINE_PX)))
    if len(lines) > room:
      lines = lines[:room]
      last = lines[-1].rstrip(' /,…')
      lines[-1] = (last if len(last) < LABEL_WRAP else last[:LABEL_WRAP - 1]) + '…'
    return '<br>'.join(lines)

  for trace in fig.data:
    name = trace.name
    colour = owner_type_colors.get(name, '#9A928C')
    trace.update(
      text=[fit_label(name, v) if (v or 0) > 0 else '' for v in (trace.y or [])],
      textposition='inside',
      insidetextanchor='middle',
      textangle=0,                      # always horizontal
      constraintext='none',
      textfont=dict(size=LABEL_SIZE, family=FONT_FAMILY, color=text_on(colour)),
      hovertemplate=(f'<b>{name}</b><br>%{{y}} project<extra></extra>' if list(trace.y or [0])[0] == 1
                     else f'<b>{name}</b><br>%{{y}} projects<extra></extra>'),
    )

  fig.update_layout(
    title=dict(text='Single-Owner Community Energy Projects by Owner Type'),
    showlegend=False,
    uniformtext=dict(minsize=12, mode='show'),   # labels stay 12px (they are already cut to fit)
    margin=dict(l=0, r=0, t=40, b=0),
    meta={'margin_t': 40},              # kept after apply_display_template (smaller gap under the title)
  )
  return fig

def create_multi_owner_semicircles_internal(df):
  """
  Shared-ownership projects as a grid of semicircles (key 'multi_owner_semicircles').
  One half-donut per multi-owner project, each slice = one owner sized by its ownership %,
  coloured by owner category: the first owner of a category gets the category's brand
  colour (as in the legend), a second owner of the same category the dark shade, a third
  a lighter tint. % labels inside, "N owners" under the arc, one legend entry per owner
  category under the grid.
  How the half is drawn: each pie gets one extra, see-through slice as big as all the
  others together, so only the top half shows. Its domain is twice the arc's height and
  reaches down behind the next row; rows are added top to bottom, so each row sits on top
  of the see-through half of the row above and keeps its hover.
  Sizes itself to the card: everything is placed in fractions of the chart's height, so
  set the card's plot_height in the designer (e.g. the same as the single-owner card) and
  the arcs grow or shrink to fit. No layout.meta height, so the page leaves it alone.
  apply_display_template is NOT applied to this figure.
  """
  COLS      = 3             # semicircles per row
  # one row, in units: title line + arc radius + gap under the arc ("N owners" sits inside)
  T_U, R_U, G_U = 0.24, 0.66, 0.22
  TOP_PX = 40              # room for the chart title (the page adds a line if it wraps)
  HOLE      = 0.55
  MIN_LABEL = 8             # slices under 8% show no % label (still in the hover)
  CLEAR     = 'rgba(0,0,0,0)'

  projects = []
  for _, row in df.iterrows():
    owners = row.get('owners') or []
    valid  = [o for o in owners if (o.get('owner_percent') or 0) > 0]
    if len(valid) < 2:
      continue
    values = [float(o['owner_percent']) for o in valid]
    if sum(values) <= 90:
      continue
    projects.append({
      'types':      [o.get('owner_type') or 'Unknown'  for o in valid],
      'categories': [o.get('owner_category') or 'Other' for o in valid],
      'values':     values,
    })

  n = len(projects)
  if n == 0:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No multi-owner projects for selected filters'))
    return fig

  cols   = min(COLS, n)
  rows_n = math.ceil(n / cols)
  row_u = T_U + R_U + G_U
  # under the last row: room for its see-through half (its domain must be a full 2R tall,
  # or the arc would shrink); the legend sits in that space
  total_u = rows_n * row_u - G_U + R_U

  def py(units_from_top):                      # units from the top of the plot area -> paper y
    return 1 - units_from_top / total_u

  fig = go.Figure()
  cats_in_use = []
  for i, p in enumerate(projects):
    r, c  = i // cols, i % cols
    x0, x1 = c / cols + 0.01, (c + 1) / cols - 0.01
    xc = (x0 + x1) / 2
    row_top  = r * row_u
    arc_top  = row_top + T_U
    baseline = arc_top + R_U                   # flat edge of the half-donut

    # colours: brand colour, then dark shade, then a lighter tint, per category
    seen, seen_cat, labels, colours = {}, {}, [], []
    for t, cat in zip(p['types'], p['categories']):
      k = seen.get(t, 0)
      seen[t] = k + 1
      labels.append(t + '\u200b' * k)          # same type twice: kept as two slices
      j = seen_cat.get(cat, 0)
      seen_cat[cat] = j + 1
      tints = (CATEGORY_COLOUR_SCHEME.get(cat) or CATEGORY_COLOUR_SCHEME['Other']).get('tints')
      order = [1, 0, 2, 3, 4]
      colours.append(tints[min(order[min(j, 4)], len(tints) - 1)])
      if cat not in cats_in_use:
        cats_in_use.append(cat)
    total = sum(p['values'])
    pcts  = [v / total * 100 for v in p['values']]

    fig.add_trace(go.Pie(
      labels=labels + [' '], values=p['values'] + [total],
      marker=dict(colors=colours + [CLEAR], line=dict(color=['white'] * len(colours) + [CLEAR],
                                                      width=1.5)),
      hole=HOLE, rotation=-90, direction='clockwise', sort=False,
      domain=dict(x=[x0, x1], y=[max(0.0, py(baseline + R_U)), py(arc_top)]),
      customdata=p['categories'] + [''],
      texttemplate=[f'{x:.0f}%' if x >= MIN_LABEL else '' for x in pcts] + [''],
      textposition='inside', insidetextorientation='horizontal',
      textfont=dict(family=FONT_FAMILY, size=FONT_SIZE,
                    color=[text_on(col) for col in colours] + [CLEAR]),
      # the see-through half gets no hover at all (hoverinfo 'none' for that slice),
      # so no empty hover box or pointer appears under the arc
      hoverinfo=['text'] * len(colours) + ['none'],
      hovertext=[f'<b>{t}</b><br>{cat}<br>{v:g}% ownership'
                 for t, cat, v in zip(p['types'], p['categories'], p['values'])] + [''],
      hovertemplate=None,
      hoverlabel=dict(bgcolor='white', bordercolor='#D1D5DD',
                      font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
      showlegend=False,
    ))
    fig.add_annotation(text=f'Project {i + 1}', xref='paper', x=xc, xanchor='center',
                       yref='paper', y=py(row_top), yanchor='top', showarrow=False,
                       font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR))
    fig.add_annotation(text=f'{len(p["values"])} owners', xref='paper', x=xc, xanchor='center',
                       yref='paper', y=py(baseline), yanchor='bottom', yshift=2, showarrow=False,
                       font=dict(family=FONT_FAMILY, size=12, color='#465578'))   # small: fits the hole

  cats_in_use = sorted(cats_in_use, key=lambda c: CATEGORY_ORDER_OWNERS.index(c)
                       if c in CATEGORY_ORDER_OWNERS else 99)
  _category_legend(fig, cats_in_use)

  fig.update_layout(
    title=dict(
      text='Ownership Structures in Select Multi-Owner Projects',
      font=dict(family=TITLE_FONT_FAMILY, size=TITLE_SIZE, color=FONT_COLOR),
      x=0.01, xanchor='left', y=0.98, yanchor='top', pad=dict(b=TITLE_PAD_B),
    ),
    margin=dict(l=0, r=0, t=TOP_PX, b=0),
    paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
    showlegend=True,
    legend=dict(orientation='h', x=0.5, xanchor='center', y=py(rows_n * row_u - G_U + 0.1),
                yanchor='top', itemclick=False, itemdoubleclick=False,
                font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
    xaxis=dict(visible=False), yaxis=dict(visible=False),
    font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR),
  )
  return fig


def _build_objective_pairs(df):
  """One row per (project, owner category, key objective)."""
  pairs = []
  for _, row in df.iterrows():
    owners = row.get('owners') or []
    objectives = row.get('key_objectives') or []
    if not owners or not objectives:
      continue
    cats = {o.get('owner_category') or 'Other' for o in owners}
    for cat in cats:
      for obj in objectives:
        pairs.append({'record_id': row.get('record_id'), 'owner_category': cat, 'objective': obj})
  return pd.DataFrame(pairs) if pairs else pd.DataFrame()


def create_ownership_objectives_heatmap_internal(df):
  """Heatmap: key objective (rows) x owner category (columns), counted in projects.
  Look: _co_occurrence_heatmap (category colours, totals in the margins, two views)."""
  pairs_df = _build_objective_pairs(df)
  if pairs_df.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No ownership-objectives data available'))
    return fig
  return _co_occurrence_heatmap(
    pairs_df, 'objective', 42,
    'Co-Occurrence of Owner Types and Desired Outcomes', 'projects',
  )


def create_financing_top3_internal(df):
  """Top 3 financing mechanisms per owner category (% of that category's projects)."""
  pairs_df = _build_ownership_financing_pairs(df, direct_only=False)
  if pairs_df.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No ownership-financing data available'))
    return fig
  return _top_three_chart(pairs_df, 'finance_category',
                          'Most Common Financing Mechanisms by Owner Type')


def create_objectives_top3_internal(df):
  """Top 3 key objectives per owner category (% of that category's projects)."""
  pairs_df = _build_objective_pairs(df)
  if pairs_df.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No ownership-objectives data available'))
    return fig
  return _top_three_chart(pairs_df, 'objective', 'Most Common Key Objectives by Owner Type')


# ==================== EXPORT CALLABLE ====================

@anvil.server.callable
def export_ownership_chart(chart_key, img_b64, active_filters, chart_title=''):
  return export_figure_from_bytes(
    img_b64, active_filters,
    filename=f'{chart_key}_export.png',
    chart_title=chart_title,
  )
# =======================UNUSED===============================

def create_ownership_boxplot_internal(df_owners):
  df_plot = df_owners[df_owners['owner_percent'] > 0].copy()
  if df_plot.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No ownership data available'))
    return fig

  type_order = (
    df_plot.groupby('owner_category')['owner_percent']
      .median().sort_values(ascending=False).index.tolist()
  )
  color_map = {cat: _cat_colour(cat) for cat in type_order}

  fig = px.box(
    df_plot, x='owner_category', y='owner_percent', points='all',
    color='owner_category', color_discrete_map=color_map,
    category_orders={'owner_category': type_order},
    hover_data=['project_name', 'owner_type'],
  )
  fig.update_layout(
    showlegend=False, yaxis_title='', xaxis_title='',
    xaxis=dict(tickangle=20, linecolor='grey', showline=True),
    yaxis=dict(ticksuffix='%', linecolor='grey', showline=True),
    margin=dict(l=0, r=0, b=0, t=50),
    title=dict(text='Typical ownership stake by owner category'),
  )
  return fig

def create_indigenous_ownership_stacked_internal(df_owners):
  ownership_counts = (
    df_owners.groupby('indigenous_ownership')['record_id']
      .nunique().reset_index()
  )
  ownership_counts.columns = ['Category', 'Count']
  total = ownership_counts['Count'].sum()
  if not total:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No data available'))
    return fig

  ownership_counts['Percentage'] = (ownership_counts['Count'] / total) * 100
  order = [
    'Not sure', 'No Indigenous ownership',
    'Minority Indigenous owned (1-49%)', 'Half Indigenous owned (50%)',
    'Majority Indigenous owned (51-99%)', 'Wholly Indigenous owned (100%)',
  ]
  ownership_counts['Category'] = pd.Categorical(
    ownership_counts['Category'], categories=order, ordered=True
  )
  ownership_counts = ownership_counts.sort_values('Category').reset_index(drop=True)
  colors = [gradient_palette[i * 2] for i in range(len(ownership_counts))][::-1]

  fig = go.Figure()
  for i, row in ownership_counts.iterrows():
    fig.add_trace(go.Bar(
      x=[''], y=[row['Count']], name=row['Category'], orientation='v',
      text=f"<b>{row['Percentage']:.1f}%  -  {row['Category']}</b>",
      textposition='inside', marker=dict(color=colors[i]),
      hovertemplate=(
        f"<b>{row['Category']}</b><br>"
        f"Responses: {row['Count']}<br>{row['Percentage']:.1f}%<extra></extra>"
      ),
    ))
  fig.update_layout(
    title=dict(text='Indigenous project ownership'),
    barmode='stack', showlegend=False,
    xaxis=dict(visible=False), yaxis=dict(visible=False),
    margin=dict(t=50, b=0, l=0, r=0),
  )
  return fig

  def create_governance_bottlenecks_internal(df):
    KEEP = [
    'Challenges with project governance or decision-making',
    'Conflicts among stakeholders or partners',
    'Limited community engagement or support',
  ]
  rows = []
  for _, row in df.iterrows():
    bottlenecks = row.get('bottlenecks') or []
    owners      = row.get('owners') or []
    cats        = {o.get('owner_category') or 'Other' for o in owners}
    ownership_type = 'Single owner' if len(cats) <= 1 else 'Multiple owners'
    for b in bottlenecks:
      if b in KEEP:
        rows.append({'bottleneck': b, 'ownership_type': ownership_type})

  if not rows:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No governance bottleneck data available'))
    return fig

  grouped = (
    pd.DataFrame(rows)
      .groupby(['bottleneck', 'ownership_type']).size()
      .reset_index(name='count')
  )

  fig = px.bar(
    grouped, y='bottleneck', x='count', color='ownership_type',
    barmode='stack', orientation='h',
    labels={'bottleneck': '', 'count': 'Responses', 'ownership_type': ''},
    color_discrete_map={'Single owner': '#55828b', 'Multiple owners': '#e07b3a'},
    category_orders={'bottleneck': KEEP},
  )
  fig.update_yaxes(automargin=True, tickmode='linear')
  fig.update_layout(
    title=dict(text='Governance bottlenecks'),
    legend=dict(orientation='h', yanchor='bottom', y=-0.7, xanchor='center', x=0.5),
    margin=dict(l=0, r=0, t=50, b=0),
  )
  return fig

def create_collaboration_heatmap_internal(df):
  all_cats = set()
  project_cat_sets = []
  for _, row in df.iterrows():
    owners = row.get('owners') or []
    if len(owners) < 2:
      continue
    cats = sorted({o.get('owner_category') or 'Other' for o in owners})
    project_cat_sets.append(cats)
    all_cats.update(cats)

  if not project_cat_sets:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No multi-owner projects for selected filters'))
    return fig

  ordered  = [c for c in CATEGORY_ORDER_OWNERS if c in all_cats]
  ordered += [c for c in sorted(all_cats) if c not in ordered]

  matrix = pd.DataFrame(0, index=ordered, columns=ordered)
  for cats in project_cat_sets:
    for a, b in combinations(cats, 2):
      matrix.loc[a, b] += 1
      matrix.loc[b, a] += 1
    if len(cats) == 1:
      matrix.loc[cats[0], cats[0]] += 1

  max_val = matrix.values.max() or 1
  annotations = []
  for yl in ordered:
    for xl in ordered:
      val = matrix.loc[yl, xl]
      if val <= 0:
        continue
      annotations.append(dict(
        x=xl, y=yl, text=f'<b>{int(val)}</b>', showarrow=False,
        xref='x', yref='y',
        font=dict(family=FONT_FAMILY, size=11,
                  color='white' if val > max_val * 0.5 else FONT_COLOR),
      ))

  fig = go.Figure(go.Heatmap(
    z=matrix.values, x=ordered, y=ordered,
    colorscale=[[0, '#f7f9fc'], [1, dunsparce_colors[3]]],
    showscale=False, xgap=3, ygap=3,
    hovertemplate='%{y} + %{x}<br>Projects: %{z}<extra></extra>',
  ))
  fig.update_layout(
    title=dict(text=f'Owner type category collaboration (n ={len(project_cat_sets)})'),
    annotations=annotations,
    margin=dict(l=0, r=0, t=50, b=0),
    font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR),
    yaxis=dict(autorange='reversed'),
  )
  return fig