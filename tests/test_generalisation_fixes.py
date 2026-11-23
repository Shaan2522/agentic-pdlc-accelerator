"""Step 16: generic fixes for gaps the held-out run exposed. Every example here is synthetic: none is taken
from a dataset's ground truth (CLAUDE.md, held-out rules)."""

import re

from hve_assurance.agents.impact_analyst import old_value_patterns
from hve_assurance.ai.extraction import extract_requirements
from hve_assurance.ai.schemas import CandidateCriterion, CandidateRequirement, ExtractionOutput
from hve_assurance.assurance.contradictions import Constraint, check_consistency, context_tokens
from hve_assurance.assurance.units import (
    duration_from_constant,
    duration_text_patterns,
    human_duration,
    name_tokens,
    parse_duration_text,
)
from hve_assurance.assurance.versioning import constraint_changes
from hve_assurance.models import RequirementVersion

DAY = 86400


# ------------------------------------------------------------------------------------------ parsing


def test_duration_text_forms():
    def secs(t):
        return [d.seconds for d in parse_duration_text(t)]
    assert secs("reply within 30 minutes") == [1800]
    assert secs("kept for fourteen days") == [14 * DAY]
    assert secs("a 3-day grace period") == [3 * DAY]
    assert secs("renewed every two weeks") == [14 * DAY]
    assert secs("for 21 calendar days") == [21 * DAY]
    assert secs("timeout: PT36H") == [36 * 3600]
    assert secs("P2W") == [14 * DAY]
    assert secs("version 2 of 3") == [] and secs("PDF") == []
    assert parse_duration_text("within 5 working days")[0].business is True


def test_duration_constants():
    assert duration_from_constant("GRACE_PERIOD_DAYS", "3") == 3 * DAY
    assert duration_from_constant("lockoutMinutes", "15") == 900
    assert duration_from_constant("POLL_INTERVAL_MS", "60000") == 60
    assert duration_from_constant("EXPIRY", "timedelta(hours=2, minutes=30)") == 9000
    assert duration_from_constant("x-retention", "P30D") == 30 * DAY
    assert duration_from_constant("TODAY", "5") is None            # a word ending in "day" is not a unit
    assert duration_from_constant("MAX_FILE_SIZE_BYTES", "1024") is None
    assert name_tokens("lockoutMinutes") == ["lockout", "minutes"]
    assert human_duration(14 * DAY) == "2 weeks" and human_duration(3 * DAY) == "3 days"


def test_duration_patterns_find_every_common_spelling():
    pats = [re.compile(p) for p in duration_text_patterns(14 * DAY)]
    for text in ("within 14 days", "fourteen days", "a 14-day window", "two weeks", "P14D", "P2W", "336 hours"):
        assert any(p.search(text) for p in pats), text
    assert not any(p.search("within 4 days") or p.search("114 days") for p in pats)


# ------------------------------------------------------------------------------------- consistency


def _rv(rid, statement):
    return RequirementVersion(id=rid, project_id="T", version=1, statement=statement, req_type="functional")


def _dur(artifact, name, seconds, named=True):
    return Constraint("duration", artifact, name, f"{name} = {seconds}", seconds=seconds,
                      context=context_tokens(name), named=named)


REQS = [_rv("REQ-1", "A locked account shall unlock automatically after 30 minutes."),
        _rv("REQ-2", "Password reset links must expire after 24 hours.")]


def test_duration_contradiction_is_matched_to_the_right_requirement():
    cons = [_dur("src/auth.py", "ACCOUNT_UNLOCK_MINUTES", 45 * 60),      # about REQ-1, wrong value
            _dur("src/reset.py", "RESET_LINK_EXPIRY_HOURS", 24 * 3600)]   # about REQ-2, correct
    found = [f for f in check_consistency(REQS, cons) if f.kind == "contradiction"]
    assert [(f.artifact_ids, "30 minutes" in f.message, "45 minutes" in f.message) for f in found] == \
        [(["REQ-1", "src/auth.py"], True, True)]


def test_duration_equal_under_another_unit_is_consistent():
    cons = [_dur("api/openapi.yaml", "x-reset-link-expiry", 24 * 3600), _dur("web/app.js", "unlockMs", 30 * 60)]
    assert [f for f in check_consistency(REQS, cons) if f.kind == "contradiction"] == []


def test_unrelated_or_ambiguous_durations_are_not_guessed():
    reqs = REQS + [_rv("REQ-3", "Inactive sessions shall expire after 15 minutes.")]
    cons = [_dur("src/jobs.py", "CLEANUP_INTERVAL_MINUTES", 5 * 60),        # shares no context word
            _dur("src/x.py", "EXPIRY_MINUTES", 99 * 60)]                    # "expire" ties REQ-2 and REQ-3
    assert [f for f in check_consistency(reqs, cons) if f.kind == "contradiction"] == []


def test_free_text_needs_two_shared_words():
    one = [Constraint("duration", "api/openapi.yaml", "$.x.description", "Unlock after 20 minutes", seconds=1200,
                      context=context_tokens("Unlock after 20 minutes"))]
    two = [Constraint("duration", "api/openapi.yaml", "$.x.description", "Locked account unlocks after 20 minutes",
                      seconds=1200, context=context_tokens("Locked account unlocks after 20 minutes"))]
    assert not [f for f in check_consistency(REQS, one) if f.kind == "contradiction"]
    assert [f.artifact_ids for f in check_consistency(REQS, two) if f.kind == "contradiction"] == \
        [["REQ-1", "api/openapi.yaml"]]


# ----------------------------------------------------------------------------------- change impact


def test_change_request_reports_duration_changes_and_search_patterns():
    ccs = constraint_changes("Links must expire after 24 hours.", "Links must expire after 2 hours.")
    dc = next(c for c in ccs if c.kind == "duration")
    assert (dc.old, dc.new, dc.old_values, dc.new_values) == ("1 day", "2 hours", [DAY], [7200])

    class Diff:
        constraint_changes = ccs
    pats = old_value_patterns(Diff)
    assert any(re.search(p, "The reset link works for 24 hours.", re.I) for p in pats)
    assert any(re.search(p, "Valid for one day only.", re.I) for p in pats)
    assert not any(re.search(p, "Valid for 2 hours.", re.I) for p in pats)


# -------------------------------------------------------------------------- criterion provenance


class FakeProvider:
    name = "fake"

    def __init__(self, reqs):
        self.reqs = reqs

    def extract_requirements(self, document):
        return ExtractionOutput(requirements=self.reqs)

    def generate_criteria(self, statement, req_type):
        return []


def test_quoting_the_statement_does_not_make_a_source_criterion(brd_doc):
    statement = "Stored KYC documents must be encrypted at rest using AES-256."
    criterion = "Every stored document object has AES-256 server-side encryption enabled."
    fake = FakeProvider([CandidateRequirement(
        requirement_id="REQ-016", statement=statement, source_quote=statement,
        acceptance_criteria=[CandidateCriterion(text=statement, origin="source"),             # the statement itself
                             CandidateCriterion(text=criterion, origin="source")])])          # its real criterion, no ID
    rv = extract_requirements(brd_doc, fake).requirements[0]
    by_text = {ac.text: ac for ac in rv.acceptance_criteria}
    assert by_text[statement].origin == "generated" and by_text[statement].classification == "ai-proposed"
    assert any("not a criterion of REQ-016" in w for w in by_text[statement].warnings)
    assert by_text[criterion].origin == "source"


# ------------------------------------------------------------------------------- quality + extraction


def test_vague_claim_without_target_gets_missing_threshold():
    from hve_assurance.assurance.quality import rule_issues
    rules = {i.rule for i in rule_issues(_rv("REQ-9", "The settings page should be intuitive for new staff."))}
    assert {"vague-term", "missing-threshold"} <= rules
    measured = {i.rule for i in rule_issues(_rv("REQ-9", "Records must be securely deleted after seven years."))}
    assert "missing-threshold" not in measured            # a duration in words is a measurable target


def test_offline_extraction_skips_obligations_in_context_sections():
    from hve_assurance.ai.offline import OfflineProvider
    from hve_assurance.ingest.brd_parser import parse_markdown

    text = ("# BRD\n\n## 1. Background\n\nPartners must invoice monthly under current contracts.\n\n"
            "## 2. Requirements\n\nThe portal must show the invoice total.\n\n"
            "## 3. Assumptions\n\n**REQ-77**: The system shall archive invoices.\n")
    reqs = OfflineProvider().extract_requirements(parse_markdown(text, "brd.md")).requirements
    assert [r.statement for r in reqs] == ["The portal must show the invoice total.",
                                           "The system shall archive invoices."]   # an explicit ID is always kept
