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
heatmaps label every row with column labels across the top. Charts that need a set height
put it in layout.meta['height_px'] (the v2 page sizes the card from it).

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
  """Return the base hex colour for an owner_category, never raising KeyError."""
  scheme = CATEGORY_COLOUR_SCHEME.get(cat) or _FALLBACK_SCHEME
  return scheme.get('base', '#808080')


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
  """Owner-type colours in order of size inside each category: one type = the brand
  colour; several types = the category's tints from darkest (biggest) to lightest
  (smallest), so a bar or block reads dark to light. Tints come from config.py.
  df: rows with owner_type, owner_category and value_col."""
  out = {}
  for cat, part in df.groupby('owner_category'):
    order = (part.groupby('owner_type')[value_col].sum()
             .sort_values(ascending=False).index.tolist())
    scheme = CATEGORY_COLOUR_SCHEME.get(cat) or CATEGORY_COLOUR_SCHEME.get('Other / Unknown') or {}
    tints = scheme.get('tints') or [scheme.get('base', '#9A928C')]
    if len(order) == 1:
      out[order[0]] = scheme.get('base', tints[0])
      continue
    for k, t in enumerate(order):
      if k < len(tints):
        out[t] = tints[k]
      else:                                   # more types than tints: repeat the lightest
        out[t] = tints[-1]
  return out


def _category_legend(fig, cats):
  """One legend entry per owner category, in its brand colour, under the chart."""
  for cat in cats:
    fig.add_trace(go.Scatter(
      x=[None], y=[None], mode='markers',
      marker=dict(size=12, color=_cat_colour(cat), symbol='square'),
      name=cat, showlegend=True, hoverinfo='skip',
    ))


def _co_occurrence_heatmap(pairs_df, row_col, row_title_width, title, hover_noun):
  """
  Shared heatmap: rows = row_col values (financing mechanism / objective), columns = owner
  categories. Every row label shows (the chart's height is set from the number of rows),
  column labels sit across the top on two short lines, counts are written in each cell,
  empty cells are light grey, colours are the brand teal scale.
  The figure's layout.meta carries 'height_px' so the page can size the card to fit.
  """
  ROW_PX, HEADER_PX = 30, 36
  count_data = (
    pairs_df.groupby(['owner_category', row_col])['record_id']
      .nunique().reset_index(name='count')
  )
  owner_order = [c for c in CATEGORY_ORDER_OWNERS + ['Other'] if c in count_data['owner_category'].unique()]
  owner_order += [c for c in count_data['owner_category'].unique() if c not in owner_order]
  row_order = (count_data.groupby(row_col)['count'].sum()
               .sort_values(ascending=False).index.tolist())

  pivot = (count_data.pivot_table(index=row_col, columns='owner_category',
                                  values='count', fill_value=0)
           .reindex(index=row_order, columns=owner_order, fill_value=0))

  max_val = pivot.values.max() or 1
  # 0 = empty: neutral grey; anything above 0 starts at the lightest teal
  z = [[(v / max_val) for v in r] for r in pivot.values]
  scale = [[0.0, NEUTRAL_CELL], [0.0001, HEAT_SCALE[0][1]]] + [[max(f, 0.0002), c] for f, c in HEAT_SCALE[1:]]
  row_labels = [fit_text(r, row_title_width) for r in pivot.index]
  col_labels = list(owner_order)                    # one line each, across the top

  annotations = []
  for ri, rlab in enumerate(row_labels):
    for ci, clab in enumerate(col_labels):
      v = int(pivot.iloc[ri, ci])
      if v <= 0:
        continue
      annotations.append(dict(
        x=clab, y=rlab, text=f'<b>{v}</b>', showarrow=False, xref='x', yref='y',
        font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=text_on(_heat_colour(v / max_val))),
      ))

  custom = [[[str(pivot.index[ri]), owner_order[ci], int(pivot.iloc[ri, ci])]
             for ci in range(len(owner_order))] for ri in range(len(row_order))]
  fig = go.Figure(go.Heatmap(
    z=z, x=col_labels, y=row_labels, customdata=custom,
    colorscale=scale, zmin=0, zmax=1, showscale=False,
    xgap=3, ygap=3,
    hovertemplate=('<b>%{customdata[0]}</b><br>%{customdata[1]}<br>'
                   '%{customdata[2]} ' + hover_noun + '<extra></extra>'),
  ))
  height = 50 + HEADER_PX + ROW_PX * len(row_order) + 10
  fig.update_layout(
    title=dict(text=title, x=0, xanchor='left'),
    annotations=annotations,
    plot_bgcolor='#FFFFFF',
    margin=dict(l=0, r=0, b=0, t=50 + HEADER_PX),
    font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR),
    xaxis=dict(title='', side='top', tickangle=0, showgrid=False, fixedrange=True, automargin=True,
               tickfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
    yaxis=dict(title='', autorange='reversed', showgrid=False, fixedrange=True,
               tickmode='array', tickvals=row_labels, ticktext=row_labels, automargin=True,
               tickfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
    meta={'height_px': height},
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
  HIDE_BELOW = 0.025        # tiles under 2.5% of the total show no label (hover has it;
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
    labels.append(cat)
    parents.append('')
    values.append(cat_totals[cat])
    colors_list.append(_cat_colour(cat))
    templates.append('<b>%{label}</b>')

  # Owner-type (leaf) nodes: name + share of the whole
  for _, row in value_data.iterrows():
    ids_list.append(f'type::{row["owner_category"]}::{row["owner_type"]}')
    labels.append(wrap_text(row['owner_type'], width=16))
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
    hovertemplate='<b>%{label}</b><br>$%{value:,.0f}<br>%{percentRoot:.1%} of all<extra></extra>',
    marker=dict(colors=colors_list, line=dict(width=2, color='white')),
    tiling=dict(pad=3),
    pathbar=dict(visible=False),
  ))
  fig.update_layout(
    title=dict(text='Ownership Value by Owner Category in Canadian Community Energy Projects'),
    margin=dict(t=50, b=0, l=0, r=0),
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
    margin=dict(t=50, b=50, l=0, r=0),
  )
  return fig


def create_ownership_tiers_histogram_internal(df_owners):
  """
  Ownership stake sizes: a grid with one row per owner category and one column per stake
  range (<25% ... 100%). Each cell = how many owners of that category hold a stake in that
  range (darker teal = more). Row labels give the category's total owners. Same look as the
  other heatmaps on the page.
  """
  TIERS = ['<25%', '25–50%', '51–74%', '75–99%', '100%']
  ROW_PX, HEADER_PX = 34, 40

  def assign_tier(pct):
    if pct < 25:  return '<25%'
    if pct <= 50: return '25–50%'
    if pct <= 74: return '51–74%'
    if pct <= 99: return '75–99%'
    return '100%'

  df_plot = df_owners.copy()
  df_plot['owner_percent'] = pd.to_numeric(df_plot['owner_percent'], errors='coerce')
  df_plot = df_plot[df_plot['owner_percent'] > 0]
  if df_plot.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No ownership data available'))
    return fig
  df_plot['tier'] = df_plot['owner_percent'].apply(assign_tier)

  cats = [c for c in CATEGORY_ORDER_OWNERS + ['Other'] if c in df_plot['owner_category'].unique()]
  pivot = (df_plot.groupby(['owner_category', 'tier']).size().unstack(fill_value=0)
           .reindex(index=cats, columns=TIERS, fill_value=0))
  max_val = pivot.values.max() or 1
  row_labels = [f'{c} ({int(pivot.loc[c].sum())})' for c in cats]
  col_labels = [f'{t} stake' for t in TIERS]
  z = [[v / max_val for v in r] for r in pivot.values]
  scale = [[0.0, NEUTRAL_CELL], [0.0001, HEAT_SCALE[0][1]]] + [[max(f, 0.0002), c] for f, c in HEAT_SCALE[1:]]

  annotations = []
  for ri, rl in enumerate(row_labels):
    for ci, cl in enumerate(col_labels):
      v = int(pivot.iloc[ri, ci])
      if v > 0:
        annotations.append(dict(x=cl, y=rl, text=f'<b>{v}</b>', showarrow=False, xref='x', yref='y',
                                font=dict(family=FONT_FAMILY, size=FONT_SIZE,
                                          color=text_on(_heat_colour(v / max_val)))))
  custom = [[[cats[ri], TIERS[ci], int(pivot.iloc[ri, ci])] for ci in range(len(TIERS))]
            for ri in range(len(cats))]
  fig = go.Figure(go.Heatmap(
    z=z, x=col_labels, y=row_labels, customdata=custom,
    colorscale=scale, zmin=0, zmax=1, showscale=False, xgap=3, ygap=3,
    hovertemplate='<b>%{customdata[0]}</b><br>%{customdata[1]} stake: %{customdata[2]} owners<extra></extra>',
  ))
  fig.update_layout(
    title=dict(text='Distribution of Ownership Stake Sizes by Ownership Type'),
    annotations=annotations, plot_bgcolor='#FFFFFF',
    margin=dict(l=0, r=0, b=0, t=50 + HEADER_PX),
    font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR),
    xaxis=dict(side='top', tickangle=0, showgrid=False, fixedrange=True, automargin=True),
    yaxis=dict(autorange='reversed', showgrid=False, fixedrange=True, automargin=True,
               tickmode='array', tickvals=row_labels, ticktext=row_labels),
    meta={'height_px': 50 + HEADER_PX + ROW_PX * len(cats) + 20},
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
    pairs_df, 'finance_category', 60,
    'Co-Occurrence of Owner Types and Financing Mechanisms', 'projects',
  )


def create_single_owner_breakdown_internal(df):
  """
  Single-owner projects: one horizontal bar per owner category (largest at the top), split
  into its owner types, largest first, darkest-to-lightest in the category's brand tints.
  The category name sits above its bar and the number of projects at its end. Segments wide
  enough show the type's name and count; narrower ones are listed above the bar on the
  right with a colour square (same style as Capital Explorer's "Who provides capital?").
  """
  BAR_WIDTH     = 0.55
  NAME_FROM     = 0.16    # segments of at least 16% of the longest bar carry their name
  CHARS_PER_PCT = 0.8     # line length for names: ~0.8 characters per % of the longest bar
  MAX_LINES     = 2

  rows = []
  for _, row in df.iterrows():
    owners = row.get('owners') or []
    if len(owners) != 1:
      continue
    o = owners[0]
    rows.append({'owner_category': o.get('owner_category') or 'Other',
                 'owner_type': o.get('owner_type') or 'Unknown'})
  if not rows:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No single-owner projects for selected filters'))
    return fig

  counts = pd.DataFrame(rows).groupby(['owner_category', 'owner_type']).size().reset_index(name='count')
  totals = counts.groupby('owner_category')['count'].sum().sort_values(ascending=False)
  cats   = totals.index.tolist()                          # top to bottom: most projects first
  colours = _colours_by_size(counts, 'count')
  longest = totals.max() or 1
  n = len(cats)

  fig = go.Figure()
  for i, cat in enumerate(cats):
    y = n - 1 - i
    part = counts[counts['owner_category'] == cat].sort_values('count', ascending=False)
    small = []
    for _, r in part.iterrows():
      colour = colours.get(r['owner_type'], _cat_colour(cat))
      share  = r['count'] / longest
      if share >= NAME_FROM:
        label = f"{_fit_name(r['owner_type'], share * 100 * CHARS_PER_PCT, MAX_LINES)}<br><b>{r['count']}</b>"
      else:
        label = ''
        small.append((r['owner_type'], r['count'], colour))
      fig.add_trace(go.Bar(
        y=[y], x=[r['count']], orientation='h', width=BAR_WIDTH, name=r['owner_type'],
        marker=dict(color=colour, line=dict(color='white', width=2)),
        text=[label], textposition='inside', insidetextanchor='middle', textangle=0,
        constraintext='inside',
        textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=text_on(colour)),
        hovertemplate=f'<b>{r["owner_type"]}</b><br>{cat}<br>{r["count"]} project{"s" if r["count"] != 1 else ""}<extra></extra>',
        hoverlabel=dict(bgcolor='white', bordercolor='#D1D5DD',
                        font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
        showlegend=False,
      ))
    fig.add_annotation(text=f'<b>{cat}</b>', xref='paper', x=0, xanchor='left',
                       yref='y', y=y + BAR_WIDTH / 2, yanchor='bottom', yshift=3, showarrow=False,
                       font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR))
    total = int(totals[cat])
    fig.add_annotation(text=f'{total} project{"s" if total != 1 else ""}', xref='x', x=total,
                       xanchor='left', xshift=6, yref='y', y=y, yanchor='middle', showarrow=False,
                       font=dict(family=FONT_FAMILY, size=FONT_SIZE, color='#465578'))
    if small:
      fig.add_annotation(
        text='   '.join(f'<span style="color:{c}">■</span> {nm} <b>{v}</b>' for nm, v, c in small),
        xref='paper', x=1, xanchor='right', yref='y', y=y + BAR_WIDTH / 2, yanchor='bottom',
        yshift=3, showarrow=False, align='right',
        font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR))

  fig.update_xaxes(visible=False, range=[0, longest * 1.2], fixedrange=True)
  fig.update_yaxes(visible=False, range=[-0.6, n - 1 + 0.9], fixedrange=True)
  fig.update_layout(
    barmode='stack', showlegend=False,
    title=dict(text='Single-Owner Community Energy Projects by Owner Type'),
    margin=dict(l=0, r=0, t=50, b=0),
    meta={'height_px': 90 + 78 * n},
  )
  return fig


def create_multi_owner_semicircles_internal(df):
  """
  Shared-ownership projects as a small grid of donuts (key kept as
  'multi_owner_semicircles' so the page needs no change). One donut per multi-owner
  project, each slice = one owner sized by its ownership %, in its owner type's brand
  tint; % labels inside (dark or white to suit the slice); the number of owners in the
  middle; one legend entry per owner category under the grid.
  layout.meta['height_px'] = the height the grid needs, so the page can size the card.
  apply_display_template is NOT applied to this figure.
  """
  COLS       = 4            # donuts per row
  ROW_PX     = 210          # height of one row of donuts (incl. its title)
  HOLE       = 0.55
  MIN_LABEL  = 8            # slices under 8% show no % label (still in the hover)

  def _lighten(hex_color, amount):
    if not hex_color or not hex_color.startswith('#'):
      return hex_color
    r, g, b = int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)
    return '#{:02x}{:02x}{:02x}'.format(*[int(c + (255 - c) * amount) for c in (r, g, b)])

  pair_set = set()
  for _, row in df.iterrows():
    for o in (row.get('owners') or []):
      if o.get('owner_type') is not None:
        pair_set.add((o.get('owner_type'), o.get('owner_category') or 'Other'))
  owner_type_colors = get_owner_type_colors_categorical(list(pair_set))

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
  fig = make_subplots(
    rows=rows_n, cols=cols,
    specs=[[{'type': 'domain'}] * cols for _ in range(rows_n)],
    subplot_titles=[f'Project {i + 1}' for i in range(n)],
    vertical_spacing=0.12 / rows_n, horizontal_spacing=0.04,
  )
  for ann in fig.layout.annotations:                  # project titles in the body font
    ann.font = dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)

  cats_in_use = []
  for i, p in enumerate(projects):
    r, c  = i // cols + 1, i % cols + 1
    total = sum(p['values'])
    seen, labels, colours = {}, [], []
    for t in p['types']:
      k = seen.get(t, 0)
      seen[t] = k + 1
      labels.append(t + '\u200b' * k)                  # same type twice: kept as two slices
      base = owner_type_colors.get(t, '#9A928C')
      colours.append(base if k == 0 else _lighten(base, 0.28 * k))
    for cat in p['categories']:
      if cat not in cats_in_use:
        cats_in_use.append(cat)
    pcts = [v / total * 100 for v in p['values']]

    fig.add_trace(go.Pie(
      labels=labels, values=p['values'],
      marker=dict(colors=colours, line=dict(color='white', width=1.5)),
      hole=HOLE, rotation=90, direction='clockwise', sort=False,
      customdata=p['categories'],
      texttemplate=[f'{x:.0f}%' if x >= MIN_LABEL else '' for x in pcts],
      textposition='inside', insidetextorientation='horizontal',
      textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=[text_on(col) for col in colours]),
      hovertemplate='<b>%{label}</b><br>%{customdata}<br>%{value}% ownership<extra></extra>',
      hoverlabel=dict(bgcolor='white', bordercolor='#D1D5DD',
                      font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
      showlegend=False,
    ), row=r, col=c)

  cats_in_use = sorted(cats_in_use, key=lambda c: CATEGORY_ORDER_OWNERS.index(c)
                       if c in CATEGORY_ORDER_OWNERS else 99)
  _category_legend(fig, cats_in_use)

  height = 60 + ROW_PX * rows_n + 50
  fig.update_layout(
    title=dict(
      text='Ownership Structures in Select Multi-Owner Projects',
      font=dict(family=TITLE_FONT_FAMILY, size=TITLE_SIZE, color=FONT_COLOR),
      x=0.01, xanchor='left', y=0.98, yanchor='top', pad=dict(b=TITLE_PAD_B),
    ),
    margin=dict(l=0, r=0, t=70, b=40),
    paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
    showlegend=True,
    legend=dict(orientation='h', x=0.5, xanchor='center', y=-0.02, yanchor='top',
                itemclick=False, itemdoubleclick=False,
                font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
    xaxis=dict(visible=False), yaxis=dict(visible=False),
    font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR),
    meta={'height_px': height},
  )
  return fig


def create_ownership_objectives_heatmap_internal(df):
  """Heatmap: key objective (rows) x owner category (columns), counted in projects.
  Look: _co_occurrence_heatmap (every row labelled, labels across the top, brand teal)."""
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
  if not pairs:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No ownership-objectives data available'))
    return fig
  return _co_occurrence_heatmap(
    pd.DataFrame(pairs), 'objective', 60,
    'Co-Occurrence of Owner Types and Desired Outcomes', 'projects',
  )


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