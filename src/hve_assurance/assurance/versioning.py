"""Requirement versioning through change requests (spec Feature 12).

``apply_change_request`` never edits the current version. It returns a NEW ``RequirementVersion``
(``version + 1``) whose statement and criteria come from the change-request document, with source
quotes verified against that document, plus a structured diff. The caller marks the old version
``superseded``; both remain available for audit and comparison.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

from hve_assurance.ai.offline import classify_kind
from hve_assurance.assurance.units import human_duration, human_size, parse_duration_text, parse_size_text, types_in_text
from hve_assurance.hashing import hash_requirement_version
from hve_assurance.ingest.cr_parser import ParsedChangeRequest
from hve_assurance.models import AcceptanceCriterion, Classification, RequirementVersion, ReviewStatus, SourcePointer
from hve_assurance.textnorm import find_quote

CATEGORIES = {"editorial", "functional", "non-functional", "security", "compliance", "architectural"}


class ChangeRequestError(ValueError):
    pass


@dataclass
class ConstraintChange:
    kind: str                  # max-size | file-types
    old: str
    new: str
    old_values: list = field(default_factory=list)
    new_values: list = field(default_factory=list)


@dataclass
class ChangeDiff:
    cr_id: str
    requirement_id: str
    from_version: int
    to_version: int
    category: str | None
    changed_fields: list[str]
    old_statement: str
    new_statement: str
    criteria_modified: list[str]
    criteria_added: list[str]
    criteria_removed: list[str]
    criteria_unchanged: list[str]
    constraint_changes: list[ConstraintChange]
    old_hash: str
    new_hash: str

    def as_dict(self) -> dict:
        return asdict(self)

    @property
    def criteria_affected(self) -> list[str]:
        return self.criteria_modified + self.criteria_added + self.criteria_removed


def _sizes(text: str) -> list[int]:
    return sorted({s.binary for s in parse_size_text(text)})


def constraint_changes(old: str, new: str) -> list[ConstraintChange]:
    out = []
    so, sn = _sizes(old), _sizes(new)
    if so != sn:
        out.append(ConstraintChange("max-size", ", ".join(human_size(s) for s in so) or "none",
                                    ", ".join(human_size(s) for s in sn) or "none", so, sn))
    to, tn = sorted(types_in_text(old)), sorted(types_in_text(new))
    if to != tn:
        out.append(ConstraintChange("file-types", ", ".join(t.upper() for t in to) or "none",
                                    ", ".join(t.upper() for t in tn) or "none", to, tn))
    do, dn = _durations(old), _durations(new)
    if do != dn:
        out.append(ConstraintChange("duration", ", ".join(human_duration(s) for s in do) or "none",
                                    ", ".join(human_duration(s) for s in dn) or "none", do, dn))
    return out


def _durations(text: str) -> list[int]:
    return sorted({d.seconds for d in parse_duration_text(text) if not d.business})


def apply_change_request(current: RequirementVersion, cr: ParsedChangeRequest) -> tuple[RequirementVersion, ChangeDiff]:
    if not cr.cr_id or not cr.requirement_id or not cr.new_statement:
        raise ChangeRequestError(f"{cr.path}: change request is incomplete ({'; '.join(cr.warnings)})")
    if cr.requirement_id != current.id:
        raise ChangeRequestError(f"{cr.cr_id} targets {cr.requirement_id}, not {current.id}")

    new_version = current.version + 1
    lines = cr.new_statement_lines or find_quote(cr.text, cr.new_statement)
    pointer = SourcePointer(document=cr.path, section="New statement", line_start=lines[0] if lines else None,
                            line_end=lines[1] if lines else None, quote=cr.new_statement)

    old_acs = {ac.id: ac for ac in current.acceptance_criteria}
    criteria: list[AcceptanceCriterion] = []
    modified, added, removed, unchanged = [], [], [], []
    for ac_id, ac in old_acs.items():
        if ac_id in cr.ac_changes:
            text = cr.ac_changes[ac_id]
            if text is None:
                removed.append(ac_id)
                continue
            if text.strip() != ac.text.strip():
                modified.append(ac_id)
                span = find_quote(cr.text, text)
                criteria.append(AcceptanceCriterion(
                    id=ac_id, requirement_id=current.id, version=new_version, text=text, kind=classify_kind(text),
                    origin="source", classification=Classification.EXPLICIT, review_status=ReviewStatus.PROPOSED,
                    source=cr.path, source_pointer=SourcePointer(document=cr.path, section="Acceptance criteria changes",
                                                                 line_start=span[0] if span else None,
                                                                 line_end=span[1] if span else None, quote=text)))
                continue
        unchanged.append(ac_id)
        kept = copy.deepcopy(ac)
        kept.version, kept.review_status = new_version, ReviewStatus.PROPOSED   # the new version needs its own review
        criteria.append(kept)
    for ac_id, text in cr.ac_changes.items():
        if ac_id not in old_acs and text is not None:
            added.append(ac_id)
            span = find_quote(cr.text, text)
            criteria.append(AcceptanceCriterion(
                id=ac_id, requirement_id=current.id, version=new_version, text=text, kind=classify_kind(text),
                origin="source", classification=Classification.EXPLICIT, review_status=ReviewStatus.PROPOSED,
                source=cr.path, source_pointer=SourcePointer(document=cr.path, section="Acceptance criteria changes",
                                                             line_start=span[0] if span else None,
                                                             line_end=span[1] if span else None, quote=text)))

    new = RequirementVersion(
        id=current.id, project_id=current.project_id, version=new_version, title=cr.new_statement[:80],
        statement=cr.new_statement, req_type=current.req_type, source=cr.path, source_pointer=pointer,
        classification=Classification.EXPLICIT if lines else Classification.AI_PROPOSED, confidence=1.0,
        review_status=ReviewStatus.PROPOSED, acceptance_criteria=sorted(criteria, key=lambda a: a.id),
        change_request_id=cr.cr_id)
    new.content_hash = hash_requirement_version(new)

    changed = []
    if new.statement.strip() != current.statement.strip():
        changed.append("statement")
    if modified or added or removed:
        changed.append("acceptance_criteria")
    category = cr.category if cr.category in CATEGORIES else None
    diff = ChangeDiff(
        cr_id=cr.cr_id, requirement_id=current.id, from_version=current.version, to_version=new_version,
        category=category, changed_fields=changed, old_statement=current.statement, new_statement=new.statement,
        criteria_modified=modified, criteria_added=added, criteria_removed=removed, criteria_unchanged=unchanged,
        constraint_changes=constraint_changes(current.statement, new.statement),
        old_hash=current.content_hash or hash_requirement_version(current), new_hash=new.content_hash)
    return new, diff
