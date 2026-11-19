"""HTTP-style handlers for the KYC upload journey."""

from __future__ import annotations

from dataclasses import dataclass

from kyc.audit import AuditLog
from kyc.scanner import scan
from kyc.storage import DocumentStore
from kyc.upload_validator import sanitize_filename, validate_upload


@dataclass(frozen=True)
class Session:
    customer_ref: str
    active: bool = True


@dataclass(frozen=True)
class UploadRequest:
    session: Session | None
    filename: str
    content_type: str
    content: bytes
    category: str | None


@dataclass(frozen=True)
class Response:
    status: int
    body: str


def open_upload_page(session: Session | None) -> Response:
    if session is None or not session.active:
        return Response(401, "Authentication required.")
    return Response(200, "upload-page")


def handle_upload(request: UploadRequest, store: DocumentStore, audit: AuditLog) -> Response:
    session = request.session
    if session is None or not session.active:
        return Response(401, "Authentication required.")

    result = validate_upload(sanitize_filename(request.filename), request.content_type,
                             len(request.content), request.category)
    if not result.accepted:
        audit.record(session.customer_ref, request.content, "rejected-validation")
        return Response(400, result.message)

    key = store.put(session.customer_ref, request.content)
    verdict = scan(request.content)
    if verdict.infected:
        store.delete(key)
        audit.record(session.customer_ref, request.content, "rejected-malware")
        return Response(422, "The document failed the security scan.")

    audit.record(session.customer_ref, request.content, "accepted")
    return Response(201, key)
