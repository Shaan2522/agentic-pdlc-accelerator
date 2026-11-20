"""Approvals bound to artifact ID + version + content hash + approver + role + timestamp (spec Feature 14).

An approval is STALE as soon as the content hash of the current version of the approved requirement
differs from the hash that was approved. Staleness is decided only by the content hash
(CLAUDE.md invariant 5); metadata changes never make an approval stale.
"""

from __future__ import annotations

from hve_assurance.models import ApprovalStatus

ROLES = ("product-owner", "business-analyst", "architect", "qa-lead", "security", "reviewer")


def approval_state(decision: str, approved_hash: str, current_hash: str | None) -> ApprovalStatus:
    if decision == ApprovalStatus.REJECTED.value:
        return ApprovalStatus.REJECTED
    if decision != ApprovalStatus.APPROVED.value:
        return ApprovalStatus.PENDING
    if current_hash is not None and approved_hash != current_hash:
        return ApprovalStatus.STALE
    return ApprovalStatus.APPROVED
