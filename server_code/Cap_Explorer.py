"""
Cap_Explorer.py — Server module for the Capital Explorer page
=============================================================
Structure:
  1. Imports
  2. Utility functions         — text wrapping, contrast colour, category name normalisation
  3. Data filtering            — apply_filters()
  4. Data processing           — process_capital_mix_data(), get_category_order()
  5. Main callable             — get_all_capital_charts()
  6. Chart creation functions  — one per chart type
  7. Indicators calculation    — calculate_indicators_internal()
  8. Export callable           — export_capital_chart()

Display template is applied centrally in get_all_capital_charts() via
apply_display_template() from Export_Utils. Individual chart functions
only set chart-specific properties.
"""

import anvil.files
from anvil.files import data_files
import anvil.tables as tables
import anvil.tables.query as q
from anvil.tables import app_tables
import anvil.server
import pandas as pd
import numpy as np
from plotly.subplots import make_subplots
import plotly.graph_objects as go
import plotly.express as px
import textwrap
import math

from .config import (
COLOUR_MAPPING, gradient_palette, dunsparce_colors,
FONT_FAMILY, FONT_SIZE, FONT_COLOR,
)
from .Global_Server_Functions import get_data
from .Filtering import apply_filters, apply_privacy, blank_result, count_responses
from .Export_Utils import export_figure_from_bytes, apply_display_template


# ==================== UTILITY FUNCTIONS ====================

def wrap_text(text, width=15):
  """Wrap long strings with <br> tags for display inside Plotly visualisations."""
  return '<br>'.join(textwrap.wrap(text, width=width))


def get_contrast_color(hex_color):
  """
  Return 'white' or 'black' based on which gives better contrast
  against the given hex background colour (ITU-R BT.601 luminance).
  """
  if not hex_color or not hex_color.startswith('#'):
    return 'white'
  hex_color = hex_color.lstrip('#')
  r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
  return 'black' if (0.299 * r + 0.587 * g + 0.114 * b) / 255 > 0.5 else 'white'


def standardize_category_name(category):
  """
  Normalise raw category strings to the consistent display names used across all charts.
  Handles casing and phrasing variations from the survey data.
  """
  if not category:
    return category
  c = str(category).lower()
  if 'debt'      in c: return 'Debt financing'
  if 'grant'     in c: return 'Grants & non-repayable contributions'
  if 'crowdfund' in c or 'crowd fund' in c: return 'Crowdfunding'
  if 'internal'  in c: return 'Internal capital'
  if 'equity'    in c: return 'External equity investments'
  if 'community' in c: return 'Community financing'
  return category

# Short labels used when collapsing small sources into an "Other" bucket.
# Keeps "Other" labels readable in dense charts (Sankey nodes, treemap tiles, etc.)
CATEGORY_SHORT_LABELS = {
  'External equity investments':          'external equity',
  'Grants & non-repayable contributions': 'grants',
  'Debt financing':                       'debt',
  'Community financing':                  'community finance',
  'Crowdfunding':                         'crowdfunding',
  'Internal capital':                     'internal capital',
}


def group_small_sources(df, by='amount', threshold=None, min_count=None,
                        category_col='category', source_col='source',
                        amount_col='amount', record_col='record_id',
                        force_group=None, omit_categories=None):
  """
  ...
  omit_categories: optional list of category names to skip entirely.
                   Sources in these categories are never grouped — useful for
                   sparse categories (e.g. Crowdfunding) where the user wants
                   to see every source individually.
  """
  if df.empty:
    return df.copy()

  df = df.copy()
  omit_categories = omit_categories or []

  # Work out small_pairs only on the non-omitted slice of the data
  df_for_grouping = df[~df[category_col].isin(omit_categories)]

  if df_for_grouping.empty:
    # Nothing to group, but force_group might still apply below
    small_pairs = set()
  else:
    if by == 'amount':
      if threshold is None:
        raise ValueError("`threshold` is required when by='amount'")
      totals = df_for_grouping.groupby([category_col, source_col])[amount_col].sum()
      small_mask = totals < threshold

    elif by == 'pct_within_category':
      if threshold is None:
        raise ValueError("`threshold` (as a fraction, e.g. 0.03) is required when by='pct_within_category'")
      source_totals = df_for_grouping.groupby([category_col, source_col])[amount_col].sum()
      cat_totals    = df_for_grouping.groupby(category_col)[amount_col].sum()
      pct = source_totals / source_totals.index.get_level_values(category_col).map(cat_totals)
      small_mask = pct < threshold

    elif by == 'count':
      if min_count is None:
        raise ValueError("`min_count` is required when by='count'")
      counts = df_for_grouping.groupby([category_col, source_col])[record_col].nunique()
      small_mask = counts < min_count

    else:
      raise ValueError(f"Unknown grouping mode: {by!r}")

    small_pairs = set(small_mask[small_mask].index.tolist())

  # Force-include certain sources, but still respect omit_categories
  if force_group:
    forced = df[
      df[source_col].isin(force_group) &
      ~df[category_col].isin(omit_categories)
      ][[category_col, source_col]]
    small_pairs.update(map(tuple, forced.drop_duplicates().values.tolist()))

  # Rewrite small sources to "Other {short_category}"
  def relabel(row):
    key = (row[category_col], row[source_col])
    if key in small_pairs:
      short = CATEGORY_SHORT_LABELS.get(row[category_col], row[category_col])
      return f'Other {short}'
    return row[source_col]

  df[source_col] = df.apply(relabel, axis=1)
  return df


# ==================== DATA PROCESSING ====================

def process_capital_mix_data(df):
  """
  Transform the raw survey dataframe into a long-format capital mix dataframe.

  Steps:
    1. Explode capital_mix list into one row per financing item
    2. Explode debt list into one row per debt instrument
    3. Merge debt details (interest rate, repayment period) into capital mix rows
    4. Zero out time columns that do not match the row's category
    5. Convert time-to-funding strings to numeric years
    6. Normalise 'Other' / 'Not sure' source labels
  """
  # Step 1 — Explode capital_mix
  rows = []
  for _, row in df.iterrows():
    for item in (row.get('capital_mix') or []):
      rows.append({
        'record_id':                row.get('record_id'),
        'total_cost':               row.get('total_cost'),
        'name':                     item.get('name'),
        'source':                   item.get('source'),
        'category':                 item.get('category'),
        'item_type':                item.get('item_type'),
        'amount':                   item.get('amount'),
        'project_type':             row.get('project_type'),
        'stage':                    row.get('stage'),
        'province':                 row.get('province'),
        'project_scale':            row.get('project_scale'),
        'grants_time':              row.get('grants_time'),
        'debt_time':                row.get('debt_time'),
        'equity_time':              row.get('equity_time'),
        'community_time':           row.get('community_finance_time'),
        'crowdfunding_time':        row.get('crowdfunding_time'),
        'indigenous_ownership':     row.get('indigenous_ownership'),
        'all_financing_mechanisms': row.get('all_financing_mechanisms'),
        'owner_categories':         row.get('owner_categories'),
        'owner_types':              row.get('owner_types'),       # NEW
      })

  df_long = pd.DataFrame(rows)
  if df_long.empty:
    return pd.DataFrame(columns=[
      'record_id', 'total_cost', 'name', 'source', 'category', 'item_type',
      'amount', 'project_type', 'stage', 'province', 'project_scale',
      'indigenous_ownership', 'all_financing_mechanisms', 'time_to_funding',
      'owner_categories', 'owner_types'
    ])

  # Step 2 — Explode debt list
  debt_rows = []
  for _, row in df.iterrows():
    for item in (row.get('debt') or []):
      debt_rows.append({
        'record_id':        row.get('record_id'),
        'total_cost':       row.get('total_cost'),
        'name':             item.get('debt_name'),
        'source':           item.get('debt_source'),
        'debt_interest':    item.get('debt_interest'),
        'repayment_period': item.get('debt_repayment'),
      })

  # Step 3 — Merge debt details
  df_long = pd.merge(
    df_long, pd.DataFrame(debt_rows),
    on=['record_id', 'total_cost', 'name', 'source'], how='left'
  )

  # Step 4 — Zero out mismatched time columns
  time_cols = ['grants_time', 'debt_time', 'equity_time', 'community_time', 'crowdfunding_time']
  time_cats = ['Grants',      'Debt',      'Equity',      'Community finance', 'Crowdfunding']
  for col, cat in zip(time_cols, time_cats):
    df_long.loc[(df_long['category'] != cat) & df_long[col].notnull(), col] = pd.NaT

  # Step 5 — Convert time strings to numeric years
  TIME_MAP = {
    'Less than 1 year': 0.5,
    '2-3 years':        2.5,
    '4-5 years':        4.5,
    '8-10 years':       9.0,
    'More than 10 years': 11.0
  }
  def time_to_numeric(s):
    return np.nan if (pd.isna(s) or s == 'Missing value') else TIME_MAP.get(s, np.nan)

  df_long['time_to_funding'] = df_long.apply(
    lambda row: next((time_to_numeric(row[c]) for c in time_cols if pd.notna(row[c])), np.nan),
    axis=1
  )
  df_long = df_long.drop(columns=time_cols)

  # Step 6 — Normalise ambiguous source labels
  df_long['source'] = df_long['source'].replace({
    'Other':                 'Other/Unknown',
    'Other (please specify)':'Other/Unknown',
    'Not sure':              'Other/Unknown',
    'Aggregate total':       'Other/Unknown',
    'Aggregate Total':       'Other/Unknown',
    "Don't know":            'Other/Unknown',
  })
  mask = df_long['source'] == 'Other/Unknown'
  df_long.loc[mask, 'source'] = df_long.loc[mask, 'source'] + '-' + df_long.loc[mask, 'category']

  # ── TEMPORARY FIX: Reclassify CIB debt for projects 77 & 106 ──
  # TODO: Remove once survey data is recoded
  df_long.loc[
    df_long['record_id'].isin([77, 106]) & (df_long['category'] == 'Debt financing'),
    'source'
    ] = 'Public infrastructure bank/government-sponsored lender'

  df_long['category'] = df_long['category'].apply(standardize_category_name)
  return df_long


def get_category_order(df):
  """
  Return the canonical category display order (ascending by average time-to-funding).
  Internal capital and Other are excluded. Falls back to a hard-coded default if
  the dataframe is empty or missing required columns.
  """
  if df.empty or 'category' not in df.columns or 'time_to_funding' not in df.columns:
    return [
      'Grants & non-repayable contributions', 'Crowdfunding',
      'Community financing', 'External equity investments', 'Debt financing',
    ]
  averages = (
    df[~df['category'].isin(['Internal capital', 'Other'])]
      .groupby('category')['time_to_funding'].mean()
      .sort_values()
  )
  return averages.index.tolist()


# ==================== MAIN CALLABLE ====================
CHART_KEYS = [
  'box_plot', 'sankey', 'time_chart', 'stacked_bar',
  'bottleneck_chart', 'treemap', 'scale_pies', 'alt_financing_bar',
]


@anvil.server.callable
def get_all_capital_charts(**filters):
  """
  Single server call returning all chart figures plus the count summary
  (project_count, total_projects, no_results, anon_excluded).
  The privacy rule lives in Filtering.apply_privacy().
  """
  df_raw, df_raw_filtered, summary = apply_privacy(get_data(), filters)

  df_capital_mix            = process_capital_mix_data(df_raw)
  df_capital_filtered       = apply_filters(df_capital_mix, filters)
  df_capital_no_proj_filter = apply_filters(df_capital_mix, {**filters, 'proj_types': None})
  # ^ Sankey excludes proj_type filter so all project types appear as destination nodes

  if summary['no_results'] or count_responses(df_capital_filtered) == 0:
    return blank_result(CHART_KEYS, summary)

  # ── Category order — computed once, reused across charts ──
  cat_order     = get_category_order(df_capital_filtered)
  cat_order_rev = list(reversed(cat_order))

  # ── Build all charts and apply the display template to each ──
  sankey_fig = apply_display_template(create_sankey_internal(df_capital_no_proj_filter, filters.get('proj_types')))
  sankey_fig.update_layout(margin=dict(t=80))

  result = {
    'time_chart':         apply_display_template(create_time_chart_internal(df_capital_filtered,       cat_order)),
    'sankey':             sankey_fig,
    'stacked_bar':        apply_display_template(create_stacked_bar_internal(df_capital_filtered,      cat_order_rev)),
    'box_plot':           apply_display_template(create_box_plot_internal(df_raw_filtered,             cat_order_rev)),
    'bottleneck_chart':   apply_display_template(create_bottleneck_lollipop_internal(df_raw_filtered)),
    'treemap':            apply_display_template(create_treemap_internal(df_raw_filtered)),
    'scale_pies':         apply_display_template(create_scale_pies_internal(df_capital_filtered)),
    'alt_financing_bar':  apply_display_template(create_alt_financing_bar_internal(df_raw_filtered)),
  }
  result.update(summary)
  return result

# ==================== CHART CREATION ====================
# Each function sets only chart-specific properties.
# Generic styling (backgrounds, fonts, title size, margins) is handled
# by apply_display_template() in get_all_capital_charts() above.
# Title text is still set here since it is chart-specific content.

def create_box_plot_internal(df, category_order):
  """
  Box plot: each financing category's percentage share of total project costs.
  Individual data points overlaid on boxes.
  Chart-specific: x-axis tick angle, y-axis % suffix, axis lines, no legend.
  """
  relevant_columns = [
    'total_percent_grants', 'total_percent_equity', 'total_percent_debts',
    'total_percent_internal', 'total_percent_community_finance', 'total_percent_crowdfund'
  ]
  df_long = df[relevant_columns].melt(var_name='category', value_name='percent')
  df_long = df_long[df_long['percent'] > 0]
  df_long['category'] = (df_long['category']
    .str.replace('total_percent_', '', regex=False)
    .str.replace('_', ' ', regex=False)
    .apply(standardize_category_name))

  filtered_order = [c for c in category_order if c in df_long['category'].values]
  color_map = {c: COLOUR_MAPPING.get(c, '#9A928C') for c in df_long['category'].unique()}

  fig = px.box(
    df_long, x='category', y='percent', points='all', color='category',
    color_discrete_map=color_map,
    category_orders={'category': filtered_order}
  )
  fig.update_layout(
    showlegend=False,
    yaxis_title='', xaxis_title='',
    xaxis=dict(tickangle=20, linecolor='grey', showline=True),
    yaxis=dict(ticksuffix='%', linecolor='grey', showline=True),
    margin=dict(l=0, r=0, b=0),
    title=dict(text='Typical Share of Project Costs by Capital Source'),
  )
  return fig


def create_time_chart_internal(df, category_order):
  """
  Horizontal bar chart: average time-to-funding per financing category.
  Internal capital excluded. Bar labels include category name and value.
  Chart-specific: hidden axes, bar colours, auto-contrasted text colours.
  """
  df          = df[df['category'] != 'Internal capital']
  averages    = df.groupby('category')['time_to_funding'].mean().reindex(category_order)
  bar_colors  = [COLOUR_MAPPING.get(c, '#9A928C') for c in averages.index]
  text_colors = [get_contrast_color(c) for c in bar_colors]

  fig = go.Figure(data=[go.Bar(
    y=averages.index, x=averages.values, orientation='h',
    text=[f'{c}: {v:.1f} years' for c, v in zip(averages.index, averages.values)],
    textposition='inside',
    textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=text_colors),
    marker=dict(color=bar_colors)
  )])
  fig.update_layout(
    yaxis_title='', xaxis_title='', showlegend=False,
    xaxis=dict(visible=False),
    yaxis=dict(showticklabels=False),
    margin=dict(l=0, r=0, b=0),
    title=dict(text='Average Time to Secure Funding'),
  )
  return fig


def create_sankey_internal(df, proj_types=None):
  """
  Sankey: capital flow from Funding Source → Category → Project Type.
  Internal capital handled separately (no upstream source nodes).
  Links are semi-transparent versions of the category colour (COLOUR_MAPPING in config.py).
  Chart-specific: node/link colours, column headings, totals on the middle column, hover boxes.
  Note: proj_type filter excluded from input df — all project types appear.
  """
  # ── Look and feel (change here) ──
  TEXT_COLOUR      = FONT_COLOR   # dark navy from config.py (Theme 'Navy Dark')
  TECH_NODE_COLOUR = FONT_COLOR   # energy technologies (right column) in dark navy too
  OTHER_GREY       = '#9A928C'    # brand warm grey, for anything without its own colour
  LINK_OPACITY     = 0.4          # 0 = invisible links, 1 = solid
  SMALL_SOURCE_PCT = 0.05         # sources under 5% of their category are grouped into "Other …"
  SHOW_TOTALS      = True         # show the $ total under each middle-column label
  SORT_ORDER       = 'category'   # 'category' = in the order of COLOUR_MAPPING in config.py,
                                  #   biggest first within each; 'size' = biggest first
  WRAP_AT          = 28           # labels longer than this many characters wrap onto a second line
  NODE_GAP         = 0.02         # SMALLEST space between bars; each column spreads out to fill the height
  MIN_TOTAL_SHARE  = 0.03         # bars smaller than 3% of their column get the total on the SAME line
  SMALL_TECH_PCT   = 0.01         # technologies under 1% of the total are grouped as "Other technologies"
  OTHER_TECH_LABEL = 'Other technologies'

  df = df.copy()
  for col in ['project_type', 'amount', 'category', 'source']:
    if col not in df.columns:
      df[col] = None

  df['project_type'] = df['project_type'].apply(
    lambda x: x if isinstance(x, list) else ([] if pd.isna(x) else [x])
  )
  df['amount'] = pd.to_numeric(df['amount'], errors='coerce').fillna(0)

  # ── Group small sources to reduce Sankey node clutter ──
  df = group_small_sources(df, by='pct_within_category', threshold=SMALL_SOURCE_PCT)

  # Split amount evenly across project types
  df['pt_count'] = df['project_type'].apply(len).replace(0, 1)
  df['amount']   = df['amount'] / df['pt_count']
  df = df.explode('project_type').reset_index(drop=True)

  if proj_types:
    df = df[df['project_type'].isin(proj_types)]
  df = df.drop(columns=['pt_count'], errors='ignore')

  # ── Group very small technologies into "Other technologies" ──
  # Skipped when the Technology filter is used, so a chosen technology always shows by name.
  grouped_techs = []
  if not proj_types and SMALL_TECH_PCT:
    tech_totals = df.groupby('project_type')['amount'].sum()
    grand_total = tech_totals.sum() or 1
    small = [t for t, v in tech_totals.items() if v / grand_total < SMALL_TECH_PCT]
    if len(small) > 1:                       # grouping a single item would only rename it
      grouped_techs = sorted(small)
      df.loc[df['project_type'].isin(small), 'project_type'] = OTHER_TECH_LABEL

  df_internal = df[df['category'] == 'Internal capital'].copy()
  df_other    = df[df['category'] != 'Internal capital'].copy()

  sources_list    = list(df_other['source'].dropna().unique())
  categories_list = list(df_other['category'].dropna().unique())
  proj_list       = list(df['project_type'].dropna().unique())

  all_nodes = []
  for lst in (sources_list, categories_list, ['Internal capital'], proj_list):
    for item in lst:
      if item not in all_nodes:
        all_nodes.append(item)
  node_index = {label: i for i, label in enumerate(all_nodes)}

  agg_s2c = df_other.groupby(['source',   'category'],     dropna=False)['amount'].sum().reset_index()
  agg_c2p = df_other.groupby(['category', 'project_type'], dropna=False)['amount'].sum().reset_index()
  agg_i2p = df_internal.groupby(['project_type'],          dropna=False)['amount'].sum().reset_index()

  sources = ([node_index.get(r['source'])   for _, r in agg_s2c.iterrows()] +
             [node_index.get(r['category']) for _, r in agg_c2p.iterrows()] +
             [node_index.get('Internal capital')] * len(agg_i2p))
  targets = ([node_index.get(r['category'])     for _, r in agg_s2c.iterrows()] +
             [node_index.get(r['project_type']) for _, r in agg_c2p.iterrows()] +
             [node_index.get(r['project_type']) for _, r in agg_i2p.iterrows()])
  values  = list(agg_s2c['amount']) + list(agg_c2p['amount']) + list(agg_i2p['amount'])

  def make_transparent(color):
    try:
      if isinstance(color, str) and color.startswith('#') and len(color) == 7:
        r, g, b = int(color[1:3],16), int(color[3:5],16), int(color[5:7],16)
        return f'rgba({r},{g},{b},{LINK_OPACITY})'
    except Exception:
      pass
    return f'rgba(154,146,140,{LINK_OPACITY})'   # warm grey

  link_colors = (
    [make_transparent(COLOUR_MAPPING.get(r['category'], OTHER_GREY)) for _, r in agg_s2c.iterrows()] +
    [make_transparent(COLOUR_MAPPING.get(r['category'], OTHER_GREY)) for _, r in agg_c2p.iterrows()] +
    [make_transparent(COLOUR_MAPPING.get('Internal capital', OTHER_GREY))] * len(agg_i2p)
  )

  # Tiny invisible link keeps Internal capital in the middle column
  internal_idx = node_index.get('Internal capital')
  if sources_list and internal_idx is not None:
    sources     = list(sources)     + [node_index.get(sources_list[0])]
    targets     = list(targets)     + [internal_idx]
    values      = list(values)      + [0.001]
    link_colors = list(link_colors) + ['rgba(0,0,0,0)']

  valid = [(s, t, v, c) for s, t, v, c in zip(sources, targets, values, link_colors)
           if s is not None and t is not None and v and v > 0]
  if not valid:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No data for selected filters'))
    return fig

  sv, tv, vv, cv = zip(*valid)
  source_to_cat  = (df_other.groupby('source')['category'].first().to_dict()
                    if not df_other.empty else {})

  node_colors = [
    COLOUR_MAPPING.get(source_to_cat.get(n), OTHER_GREY) if n in sources_list else
    COLOUR_MAPPING.get(n, OTHER_GREY)                    if n in categories_list or n == 'Internal capital' else
    TECH_NODE_COLOUR
    for n in all_nodes
  ]

  # Labels: the middle column (instruments) also shows its $ total on a second line
  def short_money(x):
    if x >= 1e9: return f'${x/1e9:.1f}B'
    if x >= 1e6: return f'${x/1e6:.1f}M'
    if x >= 1e3: return f'${x/1e3:.0f}K'
    return f'${x:,.0f}'

  inflow, outflow = {}, {}
  for s, t, v in zip(sv, tv, vv):
    outflow[s] = outflow.get(s, 0) + v
    inflow[t]  = inflow.get(t, 0) + v
  node_value = [max(inflow.get(i, 0), outflow.get(i, 0)) for i in range(len(all_nodes))]

  def wrap(text, width=WRAP_AT):
    # Break long labels at a space so they take two short lines instead of one long one
    words, lines, line = str(text).split(), [], ''
    for w in words:
      if line and len(line) + 1 + len(w) > width:
        lines.append(line)
        line = w
      else:
        line = f'{line} {w}'.strip()
    if line:
      lines.append(line)
    return '<br>'.join(lines)

  middle = set(categories_list) | {'Internal capital'}
  middle_sum = sum(node_value[node_index[n]] for n in all_nodes if n in middle) or 1
  labels = []
  for i, n in enumerate(all_nodes):
    if SHOW_TOTALS and n in middle and node_value[i] > 1:
      money = short_money(node_value[i])
      if node_value[i] / middle_sum >= MIN_TOTAL_SHARE:
        labels.append(f'{wrap(n)}<br><b>{money}</b>')   # big bar: total on the line below
      else:
        labels.append(f'{n}  <b>{money}</b>')           # thin bar: total on the same line, so it can't collide
    else:
      labels.append(wrap(n))

  # ── Fixed order and positions for each column ──
  # Category rank comes from the order of COLOUR_MAPPING in config.py
  cat_rank = {c: r for r, c in enumerate(COLOUR_MAPPING)}
  def rank(cat):
    return cat_rank.get(cat, len(cat_rank))

  right_order = sorted(proj_list, key=lambda n: (n == OTHER_TECH_LABEL, -node_value[node_index[n]]))   # biggest first, "Other" last
  middle_nodes = [n for n in all_nodes if n in middle]
  if SORT_ORDER == 'category':
    left_order   = sorted(sources_list, key=lambda n: (rank(source_to_cat.get(n)), -node_value[node_index[n]]))
    middle_order = sorted(middle_nodes, key=lambda n: (rank(n), -node_value[node_index[n]]))
  else:   # 'size'
    left_order   = sorted(sources_list, key=lambda n: -node_value[node_index[n]])
    middle_order = sorted(middle_nodes, key=lambda n: -node_value[node_index[n]])

  columns  = [(0.001, left_order), (0.5, middle_order), (0.999, right_order)]
  col_sums = [sum(node_value[node_index[n]] for n in order) for _, order in columns]
  max_n    = max(len(order) for _, order in columns) or 1
  scale    = (1 - NODE_GAP * (max_n - 1)) / (max(col_sums) or 1)   # same scale as Plotly's bar heights

  node_x = [0.5] * len(all_nodes)
  node_y = [0.5] * len(all_nodes)
  for x, order in columns:
    heights = [node_value[node_index[n]] * scale for n in order]
    # Spread each column over the full height: whatever height the bars don't use is
    # shared out evenly as gaps (never less than NODE_GAP). Columns with fewer or
    # smaller bars therefore get more space between them.
    free = 0.998 - sum(heights)
    gap  = max(NODE_GAP, free / (len(order) - 1)) if len(order) > 1 else 0
    top  = 0.001
    for n, h in zip(order, heights):
      i = node_index[n]
      node_x[i] = x
      node_y[i] = min(max(top + h / 2, 0.001), 0.999)   # Plotly positions bars by their centre
      top += h + gap

  plain_names = [str(n) for n in all_nodes]
  hover_names = [f'{n} ({", ".join(grouped_techs)})' if n == OTHER_TECH_LABEL and grouped_techs else n
                 for n in plain_names]   # hovering "Other technologies" lists what's in it
  link_names  = [f'{plain_names[s]} → {plain_names[t]}' for s, t in zip(sv, tv)]

  fig = go.Figure(data=[go.Sankey(
    arrangement='snap',                      # keeps the order set above
    node=dict(
      x=node_x,
      y=node_y,
      align='center',
      thickness=16,
      pad=12,
      line=dict(color='white', width=1),     # thin white edge separates touching bars
      label=labels,
      color=node_colors,
      customdata=hover_names,
      hovertemplate='<b>%{customdata}</b><br>$%{value:,.0f}<extra></extra>'
    ),
    link=dict(
      source=list(sv), target=list(tv), value=list(vv), color=list(cv),
      customdata=link_names,
      hovertemplate='%{customdata}<br><b>$%{value:,.0f}</b><extra></extra>'
    ),
    textfont=dict(color=TEXT_COLOUR, family=FONT_FAMILY, size=FONT_SIZE),
  )])

  header_font = dict(family=FONT_FAMILY, size=14, color=TEXT_COLOUR, weight='bold')
  fig.update_layout(
    margin=dict(l=0, r=0, b=10, t=0),
    hoverlabel=dict(
      bgcolor='white',
      bordercolor='#D1D5DD',
      font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=TEXT_COLOUR),
    ),
    title=dict(
      text='The Landscape of Community Energy Finance in Canada',
      x=0, y=1, xanchor='left', yanchor='top',
    ),
    annotations=[
      dict(text='Sources & intermediaries',   x=0,   y=1.02, xref='paper', yref='paper',
           xanchor='left',   yanchor='bottom', showarrow=False, font=header_font),
      dict(text='Instruments / mechanisms',   x=0.5, y=1.02, xref='paper', yref='paper',
           xanchor='center', yanchor='bottom', showarrow=False, font=header_font),
      dict(text='Energy technologies',        x=1,   y=1.02, xref='paper', yref='paper',
           xanchor='right',  yanchor='bottom', showarrow=False, font=header_font),
    ],
  )
  return fig

  
def create_stacked_bar_internal(df, category_order):
  """
  Horizontal stacked bar: funding source breakdown within each category.
  Excludes Internal capital and Other.
  Shades generated per category; labels shown for segments >=5%.
  Chart-specific: barmode stack, hidden x-axis, y-axis category order, bar text colours.
  """
  df = df[~df['category'].isin(['Internal capital', 'Other'])]

  # ── Collapse sources contributing < 3% of category total ──
  df = group_small_sources(df, by='pct_within_category', threshold=0.05)

  df_grouped = df.groupby(['category', 'source'])['amount'].sum().reset_index()
  group_totals = df_grouped.groupby('category')['amount'].sum().rename('group_total')
  df_grouped = df_grouped.join(group_totals, on='category')
  df_grouped['percentage'] = df_grouped['amount'] / df_grouped['group_total'] * 100

  group_order = [c for c in category_order if c in df_grouped['category'].values]

  def generate_shades(hex_color, n):
    if not hex_color or not hex_color.startswith('#'):
      hex_color = '#9A928C'
    r, g, b = int(hex_color[1:3],16), int(hex_color[3:5],16), int(hex_color[5:7],16)
    return [f'#{min(255,int(r*(0.75+0.6*i/max(n-1,1)))):02x}'
            f'{min(255,int(g*(0.75+0.6*i/max(n-1,1)))):02x}'
            f'{min(255,int(b*(0.75+0.6*i/max(n-1,1)))):02x}' for i in range(n)]

  color_map, order_map = {}, {}
  for grp in group_order:
    srcs   = df_grouped[df_grouped['category'] == grp].sort_values('amount', ascending=False)['source'].tolist()
    shades = generate_shades(COLOUR_MAPPING.get(grp, '#9A928C'), len(srcs))
    for i, src in enumerate(srcs):
      color_map[(grp, src)] = shades[i]
      order_map[(grp, src)] = i

  df_grouped['src_order'] = df_grouped.apply(
    lambda r: order_map.get((r['category'], r['source']), 999), axis=1
  )
  all_sources = []
  for grp in group_order:
    for src in df_grouped[df_grouped['category'] == grp].sort_values('src_order')['source']:
      if src not in all_sources:
        all_sources.append(src)

  traces = []
  for src in all_sources:
    for _, row in df_grouped[df_grouped['source'] == src].iterrows():
      color = color_map.get((row['category'], src), '#9A928C')
      label = f'{src}: {row["percentage"]:.1f}%' if row['percentage'] >= 5 else ''
      traces.append(go.Bar(
        name=src,
        y=[row['category']], x=[row['percentage']], orientation='h',
        text=[label], textposition='inside',
        textfont=dict(size=FONT_SIZE, color=get_contrast_color(color), family=FONT_FAMILY),
        marker=dict(color=color),
        hovertemplate='%{fullData.name}<br>%{x:.1f}%<extra></extra>',
        showlegend=False
      ))

  fig = go.Figure(data=traces)
  fig.update_layout(
    barmode='stack', showlegend=False,
    xaxis=dict(visible=False),
    yaxis=dict(categoryorder='array', categoryarray=list(reversed(group_order))),
    margin=dict(l=0, r=0, b=0),
    title=dict(text='Sources of Capital Within Each Financing Category'),
  )
  return fig


def create_bottleneck_lollipop_internal(df):
  """
  Lollipop chart: count of projects citing each key financing bottleneck.
  Four pre-selected bottlenecks shown.
  Chart-specific: hidden axes, lollipop colours, annotation styles.
  Annotation fonts are set explicitly so apply_display_template skips them:
    - count dots: white size 16 (readable on coloured dot)
    - category labels: dark teal size 14
  """
  BOTTLENECKS_TO_SHOW = [
    'Difficulty securing up-front capital',
    'Limited access to grants or subsidies',
    'High financing costs',
    'Limited investor interest in community-led projects',
  ]

  counts_df = (df['bottlenecks'].explode().value_counts()
    .reset_index()
    .rename(columns={'index': 'bottleneck', 'bottlenecks': 'count'}))
  counts_df.columns = ['bottleneck', 'count']
  counts_df = (counts_df[counts_df['bottleneck'].isin(BOTTLENECKS_TO_SHOW)]
    .sort_values('count', ascending=True))

  # ── Guard: no bottleneck data for current filters ──
  if counts_df.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No data available for selected filters'))
    return fig

  bottlenecks = counts_df['bottleneck'].tolist()
  counts      = counts_df['count'].tolist()
  y_pos       = list(range(len(bottlenecks)))
  color       = dunsparce_colors[1]

  fig = make_subplots()

  for i, (label, count) in enumerate(zip(bottlenecks, counts)):
    fig.add_scatter(
      x=[0, count], y=[i, i], mode='lines',
      line=dict(color=color, width=6), showlegend=False, hoverinfo='skip'
    )
    # Explicit font — preserves dark teal colour through apply_display_template
    fig.add_annotation(
      text=label, x=0.1, y=i + 0.37, xanchor='left', yanchor='middle', showarrow=False,
      font=dict(family=FONT_FAMILY, size=14, color=dunsparce_colors[5])
    )
    # Explicit font — preserves white colour + larger size through apply_display_template
    fig.add_annotation(
      text=f'<b>{count}</b>', x=count, y=i, xanchor='center', yanchor='middle', showarrow=False,
      font=dict(family=FONT_FAMILY, size=16, color='white')
    )

  fig.add_scatter(
    x=counts, y=y_pos, mode='markers',
    marker=dict(size=30, color=color), showlegend=False,
    hovertemplate='<b>%{text}</b><br>Count: %{x}<extra></extra>',
    text=bottlenecks
  )
  fig.update_xaxes(visible=False, range=[0, max(counts) * 1.15] if counts else [0, 10], showgrid=False)
  fig.update_yaxes(visible=False, showgrid=False)
  fig.update_layout(
    margin=dict(l=0, r=0, b=0),
    title=dict(text='Financing Bottlenecks'),
  )
  return fig


def create_treemap_internal(df):
  """
  Treemap of the financing mechanisms used, in two views:
    trace 0 = by project count (from financing_mech, direct sources of capital only)
    trace 1 = by dollar amount  (from capital_mix)
  Only trace 0 is visible at first. The page switches views with its own two buttons
  (capital_explorer_v2: treemap_count_btn / treemap_amount_btn), so there is no
  Plotly toggle inside the chart any more.
  """
  # ── Look and feel (change here) ──
  OTHER_GREY    = '#9A928C'   # brand warm grey, for anything without its own colour
  LIGHT_TEXT    = '#FFFFFF'   # text on dark tiles
  DARK_TEXT     = FONT_COLOR  # text on light tiles (dark navy from config.py)
  LABEL_WRAP    = 20          # tile labels wrap after this many characters
  MIN_TEXT_SIZE = 12          # labels that would be smaller than this are hidden (still in the hover)

  if df.empty or 'financing_mech' not in df.columns or 'capital_mix' not in df.columns:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No data available for selected filters'))
    return fig

  # ── Count data: from financing_mech, filtered to direct sources only ──
  count_rows = []
  for _, row in df.iterrows():
    for item in (row.get('financing_mech') or []):
      if item.get('parent') != 'Direct sources of capital':
        continue
      count_rows.append({
        'record_id': row.get('record_id'),
        'source':    item.get('source'),
        'category':  standardize_category_name(item.get('category')),
      })

  # ── Amount data: from capital_mix ──
  amount_rows = []
  for _, row in df.iterrows():
    for item in (row.get('capital_mix') or []):
      amount_rows.append({
        'record_id': row.get('record_id'),
        'source':    item.get('source'),
        'category':  standardize_category_name(item.get('category')),
        'amount':    pd.to_numeric(item.get('amount'), errors='coerce') or 0,
      })

  df_count_long  = pd.DataFrame(count_rows)
  df_amount_long = pd.DataFrame(amount_rows)

  if df_count_long.empty and df_amount_long.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No financing data available'))
    return fig

  # ── Group small sources independently for each view ──
  force = ['Other', 'Not sure', 'Aggregate total', 'Aggregate Total', "Don't know", 'N/A']
  if not df_count_long.empty:
    df_count_long = group_small_sources(
      df_count_long, by='count', min_count=2,
      force_group=force, omit_categories=['Internal Capital'],
    )
  if not df_amount_long.empty:
    df_amount_long = group_small_sources(
      df_amount_long, by='pct_within_category', threshold=0.1,
      force_group=force, omit_categories=['Crowdfunding'],
    )

  # ── Aggregate to (source, category, value) ──
  df_count = (df_count_long.groupby(['source', 'category']).size().reset_index(name='value')
              if not df_count_long.empty else pd.DataFrame(columns=['source', 'category', 'value']))
  df_amount = (df_amount_long.groupby(['source', 'category'])['amount'].sum().reset_index(name='value')
               if not df_amount_long.empty else pd.DataFrame(columns=['source', 'category', 'value']))

  def text_colour(hex_colour):
    """White on dark tiles, dark navy on light tiles."""
    try:
      h = hex_colour.lstrip('#')
      r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
      return DARK_TEXT if (0.299 * r + 0.587 * g + 0.114 * b) / 255 > 0.5 else LIGHT_TEXT
    except Exception:
      return LIGHT_TEXT

  # ── One treemap trace ──
  def build_trace(grouped_df, visible, mode):
    if grouped_df.empty:
      return go.Treemap(labels=[], parents=[], values=[], visible=visible)

    # Category order follows COLOUR_MAPPING in config.py (same as the Sankey)
    cat_rank   = {c: r for r, c in enumerate(COLOUR_MAPPING)}
    categories = sorted(grouped_df['category'].unique(), key=lambda c: cat_rank.get(c, len(cat_rank)))
    cat_totals = grouped_df.groupby('category')['value'].sum().to_dict()

    ids, labels, parents, values, colours, fonts, templates = [], [], [], [], [], [], []

    for cat in categories:
      col = COLOUR_MAPPING.get(cat, OTHER_GREY)
      ids.append(f'cat::{cat}')
      labels.append(cat)
      parents.append('')
      values.append(cat_totals[cat])
      colours.append(col)
      fonts.append(text_colour(col))
      templates.append('<b>%{label}</b>')                             # category heading

    for _, r in grouped_df.iterrows():
      col = COLOUR_MAPPING.get(r['category'], OTHER_GREY)
      ids.append(f"src::{r['category']}::{r['source']}")
      labels.append(wrap_text(str(r['source']), width=LABEL_WRAP) if r['source'] else '')
      parents.append(f"cat::{r['category']}")
      values.append(r['value'])
      colours.append(col)
      fonts.append(text_colour(col))
      templates.append('%{label}<br><b>%{percentRoot:.0%}</b>')      # name + share of the whole

    if mode == 'count':
      hover = '<b>%{label}</b><br>%{value:,.0f} projects<br>%{percentRoot:.0%} of all<extra></extra>'
    else:
      hover = '<b>%{label}</b><br>$%{value:,.0f}<br>%{percentRoot:.0%} of all<extra></extra>'

    return go.Treemap(
      ids=ids, labels=labels, parents=parents, values=values,
      branchvalues='total',
      sort=True,
      visible=visible,
      marker=dict(colors=colours, line=dict(color='white', width=2)),
      tiling=dict(pad=3),
      pathbar=dict(visible=False),
      texttemplate=templates,
      textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color=fonts),
      textposition='middle center',
      hovertemplate=hover,
      hoverlabel=dict(bgcolor='white', bordercolor='#D1D5DD',
                      font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR)),
    )

  fig = go.Figure()
  fig.add_trace(build_trace(df_count,  visible=True,  mode='count'))
  fig.add_trace(build_trace(df_amount, visible=False, mode='amount'))

  fig.update_layout(
    margin=dict(l=0, r=0, b=0),
    title=dict(text='Common Financing Mechanisms used in the Dataset'),
    uniformtext=dict(minsize=MIN_TEXT_SIZE, mode='hide'),
  )
  return fig

def create_scale_pies_internal(df):
  SCALE_ORDER = [
    'Micro (< $100K)', 'Small ($100K-$1M)', 'Medium ($1M-$5M)',
    'Large ($5M-$25M)', 'Very Large ($25M-$100M)', 'Mega (> $100M)'
  ]
  scales = [s for s in SCALE_ORDER if s in df['project_scale'].values]
  if not scales:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No data available'))
    return fig

  all_cats = sorted(df['category'].unique())

  fig = go.Figure()
  n_pies = len(scales)

  for i, scale in enumerate(scales):
    sub = df[df['project_scale'] == scale]
    n   = sub['record_id'].nunique()

    # ── View A: Total Funding (dollar-weighted — sum of amount) ──
    total_by_cat = sub.groupby('category', as_index=False)['amount'].sum()
    total_by_cat = total_by_cat.sort_values('category').reset_index(drop=True)

    # ── View B: Typical Project (project-weighted — mean of project-level %s) ──
    proj_cat   = sub.groupby(['record_id', 'category'])['amount'].sum().reset_index()
    proj_total = sub.groupby('record_id')['amount'].sum()
    proj_cat['pct'] = proj_cat.apply(
      lambda r: (r['amount'] / proj_total[r['record_id']] * 100)
      if proj_total[r['record_id']] > 0 else 0,
      axis=1,
    )
    avg_pct = (
      proj_cat.pivot_table(index='record_id', columns='category', values='pct', fill_value=0)
        .mean()
        .reset_index()
    )
    avg_pct.columns = ['category', 'avg_pct']
    avg_pct = avg_pct.sort_values('category').reset_index(drop=True)

    pad     = 0.01
    x_start = i / n_pies + pad
    x_end   = (i + 1) / n_pies - pad
    domain  = dict(x=[x_start, x_end], y=[0.0, 1.0])

    title_style = dict(
      text=f'{scale}<br>({n} projects)',
      position='top center',
      font=dict(family=FONT_FAMILY, size=FONT_SIZE, color=FONT_COLOR),
    )

    # Trace A — Total Funding (visible)
    fig.add_trace(go.Pie(
      labels=total_by_cat['category'],
      values=total_by_cat['amount'],
      domain=domain, title=title_style,
      marker=dict(colors=[COLOUR_MAPPING.get(c, '#9A928C') for c in total_by_cat['category']]),
      texttemplate='%{percent:.1%}', textposition='inside',
      textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color='white'),
      sort=False,
      hovertemplate='<b>%{label}</b><br>$%{value:,.0f}<br>%{percent} of total<extra></extra>',
      showlegend=False, visible=True,
    ))

    # Trace B — Typical Project (hidden)
    fig.add_trace(go.Pie(
      labels=avg_pct['category'],
      values=avg_pct['avg_pct'],
      domain=domain, title=title_style,
      marker=dict(colors=[COLOUR_MAPPING.get(c, '#9A928C') for c in avg_pct['category']]),
      texttemplate='%{percent:.1%}', textposition='inside',
      textfont=dict(family=FONT_FAMILY, size=FONT_SIZE, color='white'),
      sort=False,
      hovertemplate='<b>%{label}</b><br>%{value:.1f}% avg per project<extra></extra>',
      showlegend=False, visible=False,
    ))

  # ── Dummy scatter traces to populate the standard plotly legend ──
  # Pie traces have showlegend=False to avoid duplicates across scales.
  # These invisible traces carry the legend entries instead.
  for cat in all_cats:
    fig.add_trace(go.Scatter(
      x=[None], y=[None],
      mode='markers',
      marker=dict(size=10, color=COLOUR_MAPPING.get(cat, '#9A928C'), symbol='square'),
      name=cat,
      showlegend=True,
      hoverinfo='skip',
    ))

  # ── Visibility: pie traces toggle; legend traces stay visible always ──
  n_legend      = len(all_cats)
  vis_total     = [True,  False] * n_pies + [True] * n_legend
  vis_avg       = [False, True]  * n_pies + [True] * n_legend

  fig.update_layout(
    title=dict(text='Funding Mix by Project Scale'),
    showlegend=True,
    legend=dict(orientation='h', y=-0.15, x=0.5, xanchor='center'),
    xaxis=dict(visible=False),
    yaxis=dict(visible=False),
    updatemenus=[dict(
      type='buttons', direction='left',
      buttons=[
        dict(label='Total Funding',   method='update', args=[{'visible': vis_total}]),
        dict(label='Typical Project', method='update', args=[{'visible': vis_avg}]),
      ],
      pad={'r': 10, 't': 10}, showactive=True,
      x=0.5, y=1.12, xanchor='left', yanchor='top',
      bgcolor='rgba(255,255,255,0.8)', bordercolor='gray', borderwidth=1,
    )],
    margin=dict(l=0, r=0, b=80, t=40),
  )
  return fig


def create_alt_financing_bar_internal(df):
  """
  Horizontal stacked bar chart: project count per grouped financing category,
  stacked by individual source/mechanism within each group.
  Source labels render INSIDE each segment, wrapped to a fixed width; Plotly
  then shrinks each label's font as needed so it fits its segment.
  """
  CATEGORY_TO_GROUP = {
    'Feed-in tariffs/power purchase agreements': 'Revenue support mechanisms',
    'Loan guarantees/credit enhancements':       'Risk reduction & credit enhancement',
    'Tax credits/accelerated depreciation':      'Tax & cost reduction incentives',
    'Leasing/third-party ownership models':      'Delivery & ownership structures',
    'Public Private Partnership (P3)':           'Delivery & ownership structures',
  }

  GROUP_TO_COLOUR_KEY = {
    'Revenue support mechanisms':          'Feed-in tariffs/power purchase agreements',
    'Risk reduction & credit enhancement': 'Loan guarantees/credit enhancements',
    'Tax & cost reduction incentives':     'Tax credits/accelerated depreciation',
    'Delivery & ownership structures':     'Leasing/third-party ownership models',
  }

  GROUP_ORDER = [
    'Revenue support mechanisms',
    'Risk reduction & credit enhancement',
    'Tax & cost reduction incentives',
    'Delivery & ownership structures',
  ]

  if df.empty or 'financing_mech' not in df.columns:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No financing mechanism data available'))
    return fig

  flat = pd.json_normalize(df['financing_mech'].explode().dropna())
  if flat.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No financing mechanism data available'))
    return fig

  parents_of_interest = [
    'Alternative financing structures and partnership models',
    'Financial support instruments',
  ]
  sub = flat[flat['parent'].isin(parents_of_interest)].copy()
  if sub.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No data for selected filters'))
    return fig

  sub['group'] = sub['category'].map(CATEGORY_TO_GROUP)
  sub = sub[sub['group'].notna()]
  sub = sub[~sub['source'].astype(str).str.strip().str.lower().eq("don't know")]

  if sub.empty:
    fig = go.Figure()
    fig.update_layout(title=dict(text='No data for selected filters'))
    return fig

  df_grouped = sub.groupby(['group', 'category', 'source'], as_index=False)['count'].sum()

  def generate_shades(base_color, n):
    if not base_color or not base_color.startswith('#'):
      base_color = '#9A928C'
    if n == 1:
      return [base_color]
    r, g, b = int(base_color[1:3],16), int(base_color[3:5],16), int(base_color[5:7],16)
    shades = []
    for i in range(n):
      amount = 0.55 * i / (n - 1)
      nr = int(r + (255 - r) * amount)
      ng = int(g + (255 - g) * amount)
      nb = int(b + (255 - b) * amount)
      shades.append(f'#{nr:02x}{ng:02x}{nb:02x}')
    return shades

  def text_color_for(bg):
    if not bg or not bg.startswith('#') or len(bg) < 7:
      return '#000000'
    r, g, b = int(bg[1:3],16), int(bg[3:5],16), int(bg[5:7],16)
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return '#000000' if luminance > 150 else '#ffffff'

  WRAP_WIDTH    = 14   # chars per line before wrapping (lower = more lines, larger font)
  MAX_FONT_SIZE = 11   # starting size; Plotly shrinks from here to fit each segment

  groups_with_data = [g for g in GROUP_ORDER if g in df_grouped['group'].values]

  traces = []
  for grp in groups_with_data:
    grp_data = df_grouped[df_grouped['group'] == grp].sort_values('count', ascending=False)

    colour_key = GROUP_TO_COLOUR_KEY.get(grp, grp)
    base       = COLOUR_MAPPING.get(colour_key, '#9A928C')
    shades     = generate_shades(base, len(grp_data))

    for i, (_, row) in enumerate(grp_data.iterrows()):
      color = shades[i]
      label = str(row['source'])
      hover = (f"<b>{label}</b>"
               f"<br>Category: {row['category']}"
               f"<br>Count: %{{x}}<extra></extra>")

      traces.append(go.Bar(
        name=label,
        y=[grp],
        x=[row['count']],
        orientation='h',
        marker=dict(color=color),
        text=[wrap_text(label, width=WRAP_WIDTH)],
        textposition='inside',
        insidetextanchor='middle',
        textangle=0,
        constraintext='inside',     # shrink the label until it fits the segment
        textfont=dict(family=FONT_FAMILY, size=MAX_FONT_SIZE, color=text_color_for(color)),
        cliponaxis=False,
        hovertemplate=hover,
        showlegend=False,
      ))

  fig = go.Figure(data=traces)
  fig.update_layout(
    barmode='stack',
    bargap=0.3,                     # taller bars = more vertical room = less shrinking
    showlegend=False,
    xaxis=dict(title='Number of projects', linecolor='grey', showline=True, tickformat='d'),
    yaxis=dict(categoryorder='array', categoryarray=list(reversed(groups_with_data))),
    margin=dict(l=0, r=0, b=20, t=40),
    title=dict(text='Alternative Structures and Support Mechanisms Reported by Respondents'),
  )
  return fig
# ==================== EXPORT CALLABLE ====================

@anvil.server.callable
def export_capital_chart(chart_key, img_b64, active_filters, chart_title=''):
  return export_figure_from_bytes(
    img_b64,
    active_filters,
    filename=f'{chart_key}_export.png',
    chart_title=chart_title,
  )