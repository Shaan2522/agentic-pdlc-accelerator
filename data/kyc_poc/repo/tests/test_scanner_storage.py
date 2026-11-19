import pytest

from kyc.api import Session, UploadRequest, handle_upload
from kyc.audit import AuditLog
from kyc.scanner import SIMULATED_SIGNATURE
from kyc.storage import DocumentStore


def _upload(content: bytes, store: DocumentStore):
    request = UploadRequest(Session("CUST-0002"), "doc.pdf", "application/pdf", content, "proof_of_address")
    return handle_upload(request, store, AuditLog())


def test_clean_document_stored_after_scan():
    """Verifies: AC-015-01."""
    store = DocumentStore()
    assert _upload(b"%PDF-1.7 clean", store).status == 201
    assert len(store.objects) == 1


def test_infected_document_never_stored():
    """Verifies: AC-015-02."""
    store = DocumentStore()
    response = _upload(b"%PDF-1.7 " + SIMULATED_SIGNATURE, store)
    assert response.status == 422
    assert store.writes == [], "infected content must never be written to storage"


@pytest.mark.verifies("AC-016-01")
def test_stored_object_encrypted_aes256():
    store = DocumentStore()
    _upload(b"%PDF-1.7 clean", store)
    assert all(obj.encryption == "AES256" for obj in store.objects.values())
