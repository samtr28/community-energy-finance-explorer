"""
popup_texts.py: every "i" popup's text in one place.
=====================================================
Edit the wording here, in the triple-quoted text (HTML: <p>...</p>, <strong>bold</strong>,
<br> for a line break). Each popup has a key, a title and its text.

Use from any page:
    from ..popup_texts import show_popup
    show_popup('pilot')          # Pilot dataset notice
    show_popup('how_to_ce')      # How to use: Capital Explorer
    show_popup('terms_ce')       # Key terms: Capital Explorer
    show_popup('terms_om')       # Key terms: Ownership Models

To add a popup: copy one entry, give it a new key, title and text.
"""

from anvil import alert, RichText


POPUPS = {

  # ---------- shared by every data page ----------
  'pilot': (
    "Pilot dataset notice",
    """<p>
 This is a growing pilot dataset, not a complete national census of community-led clean energy in Canada. The results show patterns from participating projects only. As more project teams contribute data, the insights will become more complete and more reflective of the diversity of projects across the country. Help make the Navigator more accurate and representative by adding your project or encouraging your network to contribute data.
</p>""",
  ),

  # ---------- Capital Explorer ----------
  'how_to_ce': (
    "How to use this page",
    """<p><strong>Start with the filters</strong></p>
<p>The landing page gives you a good overview of project financing sources nationally, based on the current dataset. Use the filters to focus on projects by technology, province or territory, project stage, total project cost, and Indigenous ownership. Every chart on this page updates based on your selections.</p>

<p><strong>Read the charts as a set</strong></p>
<p>Each chart shows the financing story from a different angle. Start with the big-picture capital pathways, then scroll down to see how financing mixes vary by project cost, which financing mechanisms appear most often, who provides capital within each category, how long funding takes, and how much each source typically contributes.</p>

<p><strong>Remember the default view</strong></p>
<p>Mega projects over $100M are excluded by default, because a small number of very large projects can dominate the totals and make other patterns harder to see. You can include them using the Project Cost filter — or, even better, check all other project types and look at mega projects as a separate category.</p>

<p><strong>Use this for learning, not ranking</strong></p>
<p>The charts are designed to help you explore patterns and ask better questions, such as: What financing mixes are common for projects like mine? What role do grants or community investment tend to play? Where might new financing mechanisms or partnerships be needed?</p>
<p>The visuals should not be read as a ranking of projects, technologies, communities, or financing sources.</p>

<p><strong>Interpret results as a pilot dataset</strong></p>
<p>Results reflect the projects currently included in the Navigator. As more project teams contribute data, the patterns may shift as they become more complete and more representative.</p>""",
  ),
  'terms_ce': (
    "Key terms used on this page",
    """<p>
  <strong>Capital stack:</strong> the mix of funding sources that add up to the total project cost.<br><br>
  <strong>Capital source:</strong> where the money comes from, such as government programs, bank or non-bank lenders, investors, community members, owners, or partners.<br><br>
  <strong>Financing category:</strong> a broad grouping of capital, such as grants, debt, community financing, external equity, or internal capital.<br><br>
  <strong>Financing mechanism:</strong> the practical way capital is raised or provided, including through the use of financial instruments such as a term loan, grant, community bond, co-op share, or other arrangements such as crowdfunding campaigns, or owner contributions.<br><br>
  <strong>Total project cost:</strong> the full capital cost of the project deployed through the construction phase until the project becomes operational. This is different from annual operating costs.
</p>""",
  ),

  # ---------- Ownership Models ----------
  'how_to_om': (
    "How to use this page",
    """<p><strong>Start with the filters</strong></p>
<p>The default view gives you a broad picture of ownership structures in the current dataset. Use the filters to focus on projects by technology, province or territory, project stage, project scale, and Indigenous ownership. Every chart on this page updates based on your selections.</p>

<p><strong>Read the charts as a set</strong></p>
<p>Each chart shows the financing story from a different angle. Start with the big-picture capital pathways, then scroll down to see how financing mixes vary by project cost, which financing mechanisms appear most often, who provides capital within each category, how long funding takes, and how much each source typically contributes.</p>

<p><strong>Read ownership as a structure, not a full governance map</strong></p>
<p>This page shows ownership stakes reported by project teams, including percentage ownership and, where available, dollar-value ownership. Ownership can show who has a financial stake in a project and who may share in project value, but it does not fully describe governance arrangements, voting rights, board structures, or decision-making authority.</p>

<p><strong>Look at both percentage and dollar-value ownership</strong></p>
<p>Percentage ownership shows how project ownership is divided among different owner types. Dollar-value ownership helps show the scale of that participation. Both views matter because a small ownership percentage in a very large project may still represent a significant financial stake.</p>

<p><strong>Use this for learning, not ranking</strong></p>
<p>The charts are designed to help users explore ownership patterns and ask better questions, such as: Who holds ownership stakes in projects like mine? How does ownership vary by technology, region, or project scale? Where do Indigenous, community, public, private, or partnership-based ownership structures appear? The visuals should not be read as a ranking of projects, communities, ownership models, or owner types.</p>

<p><strong>Interpret results as a pilot dataset</strong></p>
<p>Results reflect the projects currently included in the Navigator. As more project teams contribute data, the ownership patterns may shift as they become more complete and more representative.</p>

<p><strong>Use case studies for deeper governance stories</strong></p>
<p>The dashboard focuses on ownership structures that can be summarized across projects. More detailed questions about governance, decision-making, benefit sharing, and partnership arrangements are explored in the Navigator's case studies, where individual project stories can be described in more context (coming soon).</p>""",
  ),

  'terms_om': (
    "Key terms used on this page",
    """<p>
  <strong>Ownership structure:</strong> how ownership of a project is divided among different owners or owner types. In the Navigator, ownership is shown using project-reported ownership shares and, where available, dollar-value ownership stakes.<br><br>
  <strong>Ownership share:</strong> the percentage of a project owned by a given owner or owner type. For example, if a cooperative owns 40 percent of a project, its ownership share is 40 percent.<br><br>
  <strong>Dollar-value ownership stake:</strong> the estimated dollar value of an ownership share, based on the reported project value or total project cost. This helps show the scale of ownership participation, since a small percentage in a very large project may still represent a significant financial stake.<br><br>
  <strong>Owner type:</strong> the kind of organization or entity that holds an ownership stake in a project. Survey responses included many owner types (27), which we grouped into broader categories to make the dashboard easier to read.<br><br>
  <strong>Ownership category:</strong> a simplified grouping of owner types used for visualization.
</p>""",
  ),

  # ---------- Outcomes & Impacts ----------
  'how_to_oi': (
    "How to use this page",
    """<p><strong>Start with the filters</strong></p>
<p>The default view gives you a broad picture of outcomes and impacts reported by projects in the current pilot dataset. Use the filters to focus on projects by technology, province or territory, project stage, project scale, and Indigenous ownership. Every chart on this page updates based on your selections.</p>

<p><strong>Read outcomes as reported signals</strong></p>
<p>This page shows outcomes, impacts, and objectives reported by project teams. Some may be measured results, while others may be intended, expected, or estimated benefits, depending on the project stage and the information available.</p>

<p><strong>Look across different kinds of value</strong></p>
<p>Community energy projects can create value in more than one way. The charts include environmental outcomes, such as GHG reductions; economic outcomes, such as jobs and financial returns; and community outcomes targeted by various projects such as energy cost reductions, resilience, education, and energy sovereignty.</p>

<p><strong>Use this for learning, not ranking</strong></p>
<p>The charts are designed to help users explore patterns and ask better questions, such as: What outcomes are projects aiming for? What kinds of benefits are commonly reported? How are climate, economic, financial, and community impacts being described? The visuals should not be read as a ranking of projects, technologies, communities, or impact types.</p>

<p><strong>Interpret impact data with caution</strong></p>
<p>Outcomes can be reported and measured in different ways. For example, GHG reductions may be calculated using different tools, jobs may be temporary or ongoing, and financial returns may mean different things across projects. Where possible, the Navigator shows how project teams reported or calculated these outcomes.</p>

<p><strong>Interpret results as a pilot dataset</strong></p>
<p>Results reflect the projects currently included in the Navigator. As more project teams contribute data, the outcome and impact patterns may shift as they become more complete and more representative.</p>""",
  ),
}


def show_popup(key, extra_buttons=None):
  """Open the popup with this key (see POPUPS above).
  extra_buttons: optional list of (label, value) shown before Close, e.g.
  [("Full category definitions", 'categories')]. Returns the value of the button
  clicked (None for Close), so the page can open something else next."""
  title, text = POPUPS[key]
  body = RichText(content=text, format='restricted_html', role='lead')
  buttons = list(extra_buttons or []) + [("Close", None)]
  return alert(content=body, title=title, large=True, buttons=buttons)