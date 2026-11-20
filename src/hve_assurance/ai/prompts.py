"""Prompts for LLM providers. Every prompt restates the trust model: the model proposes, the
application verifies (quotes, IDs, links) and humans approve."""

SYSTEM_BASE = (
    "You are a requirements-engineering assistant inside an assurance tool. Your output is a PROPOSAL that "
    "deterministic code will verify and humans will approve. Never invent identifiers, quotes, files or tests. "
    "When unsure, leave a field null or omit the item. Respond only with JSON matching the given schema."
)

EXTRACT = """Extract the software requirements from the business document below.

Rules:
- A requirement is an obligation on the system or the user journey (typically "shall", "must", "should",
  or an ID-labelled statement). Background, purpose, scope notes, glossary entries and assumptions are NOT requirements.
- requirement_id: copy the ID exactly as written next to the requirement (e.g. a bold "XYZ-123"), otherwise null.
- statement: the requirement text without its ID label.
- source_quote: a VERBATIM passage copied from the document that supports the requirement (no paraphrasing).
- source_section: the heading text of the section that contains it.
- classification: "explicit" if directly stated; "derived" only if it logically follows from explicit text (quote that text);
  "ai-proposed" for a requirement you believe is missing (source_quote null).
- req_type: functional | non-functional | security | compliance | other.
- acceptance_criteria: only criteria WRITTEN in the document for that requirement, each with criterion_id exactly as
  written (or null), text, kind (positive | negative | boundary | other), origin "source" and a verbatim source_quote.
- confidence: 0-1.

Document path: {path}

<document>
{text}
</document>"""

GENERATE_CRITERIA = """Propose acceptance criteria for this requirement, which has none in its source document.

Requirement ({req_type}): {statement}

Rules: each criterion must describe an observable, testable outcome. Cover the positive case, at least one negative /
failure case, and a boundary case when the requirement states a limit. If the requirement is too vague to test, propose
the criterion that would make it testable and use a placeholder like "<threshold>" instead of inventing a number.
Set origin to "generated", criterion_id null, source_quote null. Return 1-4 criteria."""

RECOMMEND_LINKS = """Propose trace links for the relationship: {purpose}.

For each SOURCE choose at most ONE target from the TARGETS list whose meaning it most directly satisfies. Skip a
source if no target clearly fits - a missing link is better than a wrong one. Use only IDs exactly as listed.
score: 0-1 confidence. rationale: one short sentence citing the matching meaning.

SOURCES:
{sources}

TARGETS:
{targets}"""

QUALITY = """Review the quality of each requirement below. Quality checks are advisory: they never decide whether a
business requirement is valid.

Check: clarity (vague terms such as "quickly", "user-friendly", "secure" without criteria), measurability (missing
numeric thresholds or units), atomicity (several independent behaviours in one statement), testability (no observable
response), completeness (missing failure condition), and security/privacy gaps for personal data.
For each issue give the rule, severity, the exact triggering words as evidence, and a short message. Add up to two
clarifying questions and, only when useful, a measurable rewrite that does not invent business facts (use
placeholders like "<N seconds>"). Return one review per requirement_id, with an empty issues list when it is fine.

REQUIREMENTS:
{items}"""

EXPLAIN_IMPACT = """A requirement changed. Deterministic analysis already selected the artifacts below as possibly
affected. For each item explain in one or two sentences WHY it may need to change, based on the change summary and
the item's evidence. Do not add items, do not drop items, and use only the keys listed. If an item looks unaffected,
say so plainly - a human will decide.

CHANGE:
{change}

ITEMS:
{items}"""
