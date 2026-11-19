from kyc.api import Session, UploadRequest, handle_upload, open_upload_page
from kyc.audit import AuditLog
from kyc.storage import DocumentStore

PDF = b"%PDF-1.7 synthetic test document"


def _request(session=Session("CUST-0001"), category="proof_of_identity", content=PDF):
    return UploadRequest(session, "id.pdf", "application/pdf", content, category)


def test_authenticated_customer_can_open_upload_page():
    """A customer with an active online-banking session can open the upload page."""
    assert open_upload_page(Session("CUST-0001")).status == 200


def test_unauthenticated_upload_returns_401():
    """Verifies: AC-010-02."""
    response = handle_upload(_request(session=None), DocumentStore(), AuditLog())
    assert response.status == 401


def test_missing_category_rejected_with_400():
    """Verifies: AC-011-01."""
    response = handle_upload(_request(category=None), DocumentStore(), AuditLog())
    assert response.status == 400


def test_each_upload_attempt_audited_once():
    """Accepted and rejected upload attempts each produce exactly one audit event."""
    audit = AuditLog()
    handle_upload(_request(), DocumentStore(), audit)
    handle_upload(_request(category=None), DocumentStore(), audit)
    assert [e.outcome for e in audit.events] == ["accepted", "rejected-validation"]
