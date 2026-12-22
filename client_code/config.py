# config.py — Client module
# =========================
# Colours, palettes, and font constants shared across the whole app.
# This is a CLIENT module — importable from both client forms and server modules.
# Do NOT import server-only libraries (plotly, pandas, etc.) here.

from anvil import app

def theme_colour(name, fallback):
  """
  A colour from Theme > Colour Scheme, looked up by its name (e.g. 'Orange').
  Uses `fallback` if the theme isn't available here or the name isn't found.
  Names with a trailing space in the theme (e.g. 'Lime Green ') are found too.
  """
  try:
    colours = app.theme_colors
    for key in (name, name + ' '):
      if key in colours:
        return colours[key]
  except Exception:
    pass
  return fallback

# ==================== DISPLAY FONT CONSTANTS ====================
# Used by apply_display_template() in Export_Utils.py (server)
# and available to client forms for any custom UI styling.

FONT_FAMILY  = 'Arial, sans-serif'   # body — tick labels, legend, bar text
TITLE_FONT_FAMILY = '"Century Gothic", Questrial, Arial, sans-serif'  # title — matches site headings
FONT_SIZE   = 14   # base size — tick labels, legend, hover, bar text
FONT_COLOR  = theme_colour('Navy Dark', '#111F3C')   # dark navy chart text (was black)
TITLE_SIZE  = 20    # noticeably larger than body text
TITLE_PAD_B = 14    # pixels of space between title and plot area
MARGIN_TOP  = 52    # top margin — must be large enough to fit the title


# ==================== COLOUR PALETTE ====================

# Dunsparce palette — full ordered list
dunsparce_colors = [
  '#005694',  # 0  dark blue
  '#0FAFB9',  # 1  teal
  '#d7da7c',  # 2  yellow-green
  '#76b37f',  # 3  green
  '#f5aa1c',  # 4  amber
  '#00504a',  # 5  dark teal
  '#DE7002',  # 6  orange
  '#83d5ca',  # 7  light teal
  '#c63527',  # 8  red
  '#7b38c7',  # 9  purple
  '#CAEFF1',  # 10 very light teal
  '#7e570f',  # 11 dark brown
  '#002754',  # 12 navy
  '#F9D88B',  # 13 light yellow
  '#2d847b',  # 14 slate teal
  '#c2ddff',  # 15 light blue
  '#392000',  # 16 very dark brown
  '#e99286',  # 17 salmon
  '#f8f8f8',  # 18 off-white
  '#8e9099',  # 19 grey
]

# Gradient palette (dark teal → dark brown, for sequential data)
gradient_palette = [
  '#003c30', '#01665e', '#35978f', '#80cdc1', '#c7eae5',
  '#f5f5f5', '#f6e8c3', '#dfc27d', '#bf812d', '#8c510a', '#543005'
]


# ==================== CATEGORY COLOUR MAPPING ====================
# Maps financing category names (and their variants) to brand colours.

# Financing category colours, read from Theme > Colour Scheme by name.
# To change a category's colour, change the theme colour (or the name used here).
_DEBT      = theme_colour('Orange',           '#ED781B')
_COMMUNITY = theme_colour('Teal',             '#0FAFB9')
_GRANTS    = theme_colour('Blue',             '#005493')
_INTERNAL  = theme_colour('Purple',           '#8462B5')
_EQUITY    = theme_colour('Lime Green',       '#C6CC76')
_CROWD     = theme_colour('Pink',             '#B54E81')
_TAX       = theme_colour('Yellow',           '#F5AA1C')
_GUARANTEE = theme_colour('Blue',             '#005493')
_LEASING   = theme_colour('Green',            '#2D847B')
_P3        = theme_colour('Blue Lighter 2',   '#6698BE')
_FIT_PPA   = theme_colour('Green Lighter 2',  '#81B5B0')
_OTHER     = theme_colour('Grey',             '#9A928C')

COLOUR_MAPPING = {
  # The ORDER of this list is the order of the categories in the Sankey (top to bottom)
  # 1. Community financing → teal
  'Community finance':                          _COMMUNITY,
  'Community finance models':                   _COMMUNITY,
  'Community financing':                        _COMMUNITY,
  # 2. Debt financing → orange
  'Debt':                                       _DEBT,
  'Debt financing':                             _DEBT,
  # 3. Internal capital → purple
  'Internal capital':                           _INTERNAL,
  'Internal/owner-contributed capital':         _INTERNAL,
  # 4. Grants
  'Grants':                                     _GRANTS,
  'Grants & non-repayable contributions':       _GRANTS,
  # 5. External equity → lime
  'Equity':                                     _EQUITY,
  'External equity investments':                _EQUITY,
  # 6. Crowdfunding → pink
  'Crowdfund':                                  _CROWD,
  'Crowdfunding campaigns':                     _CROWD,
  'Crowdfunding':                               _CROWD,
  # Smaller financing types
  'Tax credits':                                _TAX,
  'Tax credits/accelerated depreciation':       _TAX,
  'Loan guarantees':                            _GUARANTEE,
  'Loan guarantees/credit enhancements':        _GUARANTEE,
  'Leasing':                                    _LEASING,
  'Leasing/third-party ownership models':       _LEASING,
  'Public Private Partnership (P3)':            _P3,
  'Public Private Partnership':                 _P3,
  'Feed-in tariffs/power purchase agreements':  _FIT_PPA,
  'Other':                                      _OTHER,
}

# Default category display order
CATEGORY_ORDER = [
  'Crowdfunding', 'Community finance', 'Grants', 'Debt', 'Equity', 'Internal capital'
]

# ==================== OWNER TYPE CATEGORIES ====================
# Groups the 24 owner types into 6 colour categories.
# Used by get_owner_type_colors_categorical() — see below.



# Owner category colours (brand palette, set 2026-12-21).
# Each category has its brand colour ('base') and its tint row from the brand guide
# ('tints', dark to light). The category itself (treemap headers, legends) uses its
# brand colour; its owner types get the brand colour, then the dark shade, then lighter tints.
# To change a category's colours, change its line here; every ownership chart follows.
CATEGORY_COLOUR_SCHEME = {
  'Community-based': {'base': '#0FAFB9', 'tints': ['#0A7A83', '#0FAFB9', '#3FBFC7', '#6FCFD5', '#9FDFE3']},  # teal
  'Indigenous':      {'base': '#F5AA1C', 'tints': ['#AC7714', '#F5AA1C', '#F7BB49', '#F9CC77', '#FBDDA4']},  # yellow
  'Public sector':   {'base': '#005493', 'tints': ['#003B67', '#005493', '#3376A9', '#6698BE', '#99BBD4']},  # blue
  'Private sector':  {'base': '#8462B5', 'tints': ['#5C447F', '#8462B5', '#A588CB', '#C2B0DA', '#E0D6EC']},  # purple
  'Non-profit':      {'base': '#ED781B', 'tints': ['#A65412', '#ED781B', '#F29A55', '#F6BC8D', '#FBE4D1']},  # orange
  'Other / Unknown': {'base': '#9A928C', 'tints': ['#9A928C', '#B9B2AD', '#E2DCD9']},                        # warm grey
}
CATEGORY_COLOUR_SCHEME['Other'] = CATEGORY_COLOUR_SCHEME['Other / Unknown']   # same grey

# order the tints are handed out to owner types: the brand colour, then the dark shade,
# then lighter ones. The category as a whole uses the brand colour ('base').
_TINT_ORDER = [1, 0, 2, 3, 4]


def _hex_to_rgb(h):
  h = h.lstrip('#')
  return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))

def _rgb_to_hex(r, g, b):
  return f'#{max(0,min(255,int(r))):02x}{max(0,min(255,int(g))):02x}{max(0,min(255,int(b))):02x}'

def _category_shades(scheme, n):
  """n colours for n owner types of one category, from its tint row. More types than
  tints: the extra ones are mixed between neighbouring tints."""
  tints = scheme.get('tints') or [scheme.get('base', '#9A928C')]
  order = [t for t in _TINT_ORDER if t < len(tints)] + [k for k in range(len(tints)) if k not in _TINT_ORDER]
  ordered = [tints[k] for k in order]
  if n <= len(ordered):
    return ordered[:n]
  out = list(ordered)
  k = 0
  while len(out) < n:                       # extra types: halfway mixes between tints
    a, b = _hex_to_rgb(tints[k % len(tints)]), _hex_to_rgb(tints[(k + 1) % len(tints)])
    out.append(_rgb_to_hex(*[(x + y) / 2 for x, y in zip(a, b)]))
    k += 1
  return out


def get_owner_type_colors_categorical(type_category_pairs):
  """
  Assign hex colours to owner types grouped by category.
  Types in the same category get tints of that category's brand colour.

  Args:
    type_category_pairs: iterable of (owner_type, owner_category) tuples

  Returns: dict {owner_type: hex_color}
  """
  by_category = {}
  for ot, cat in type_category_pairs:
    cat = cat if cat else 'Other / Unknown'
    by_category.setdefault(cat, []).append(ot)

  result = {}
  for cat, types in by_category.items():
    scheme = CATEGORY_COLOUR_SCHEME.get(cat, CATEGORY_COLOUR_SCHEME['Other / Unknown'])
    unique_types = sorted(set(types))
    for t, shade in zip(unique_types, _category_shades(scheme, len(unique_types))):
      result[t] = shade
  return result

# Display order for owner-type categories (used to keep types from the same
# category adjacent in pies, treemaps, and legends).
CATEGORY_ORDER_OWNERS = ['Community-based', 'Indigenous', 'Private sector', 'Public sector', 'Non-profit', 'Other / Unknown']

# ==================== PROJECT TYPE COLOURS ====================

PROJECT_TYPE_COLORS = {
  'Solar':                        '#f5aa1c',
  'Wind':                         '#c2ddff',
  'Hydro':                        '#005694',
  'Geothermal':                   '#c63527',
  'Biomass':                      '#76b37f',
  'Biofuel/Biogas':               '#d7da7c',
  'Hydrogen':                     '#83d5ca',
  'Energy storage':               '#7b38c7',
  'Building efficiency upgrades': '#2d847b',
  'Waste to energy':              '#7e570f',
  'Tidal/wave':                   '#002754',
  'Microgrid':                    '#0FAFB9',
  'Electro-mobility':             '#00504a',
}

def get_project_type_color(project_type):
  """Return the brand colour for a project type, falling back to grey."""
  return PROJECT_TYPE_COLORS.get(project_type, '#8e9099')


# ==================== SUPPORT MECHANISM GROUPS ====================
# Colours for the four support mechanism groups. Used by the Support mechanisms chart
# (Capital Explorer) and any other chart that shows these groups. Change a colour by
# changing the theme colour name; the hex is only used if that name isn't in the theme.
# The order here is also the order of the bars (top to bottom).
MECHANISM_GROUP_COLOURS = {
  'Revenue support mechanisms':          theme_colour('Navy',   '#182C56'),
  'Risk reduction & credit enhancement': theme_colour('Brick Red',   '#882922'),
  'Tax & cost reduction incentives':     theme_colour('Yellow', '#F5AA1C'),
  'Delivery & ownership structures':     theme_colour('Green',  '#2D847B'),
}

# Text colours for the group headings (the bar colours above are often too light to read
# as text). Dark versions of each colour, or Navy. Same theme-name rule as above.
MECHANISM_GROUP_TEXT_COLOURS = {
  'Revenue support mechanisms':          theme_colour('Navy', '#182C56'),
  'Risk reduction & credit enhancement': theme_colour('Brick Red',   '#882922'),
  'Tax & cost reduction incentives':     theme_colour('Yellow Rich Text', '#714700'),
  'Delivery & ownership structures':     theme_colour('Green Dark', '#1F5C56'),
}