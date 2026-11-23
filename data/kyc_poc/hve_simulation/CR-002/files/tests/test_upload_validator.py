from kyc import config
from kyc.upload_validator import sanitize_filename, validate_upload

MB = 1024 * 1024


def test_valid_pdf_accepted():
    """Verifies: AC-014-01. A small, valid PDF is still accepted under the 10 MB rule."""
    assert validate_upload("passport.pdf", "application/pdf", 1 * MB, "proof_of_identity").accepted


def test_valid_photo_formats_accepted():
    """Verifies: AC-014-01. JPG and PNG photos of a document are accepted."""
    assert validate_upload("passport.jpg", "image/jpeg", 3 * MB, "proof_of_identity").accepted
    assert validate_upload("bill.png", "image/png", 3 * MB, "proof_of_address").accepted


def test_document_at_exact_limit_accepted():
    """Verifies: AC-014-01. A document of exactly 10 MB is accepted."""
    assert config.MAX_UPLOAD_SIZE_BYTES == 10 * MB
    result = validate_upload("statement.png", "image/png", 10 * MB, "proof_of_address")
    assert result.accepted


def test_oversized_document_rejected():
    """Verifies: AC-014-02. A document one byte above 10 MB is rejected."""
    result = validate_upload("statement.jpg", "image/jpeg", 10 * MB + 1, "proof_of_address")
    assert not result.accepted


def test_unsupported_format_rejected():
    """Verifies: AC-014-03. Formats other than PDF, JPG or PNG are rejected."""
    assert not validate_upload("scan.gif", "image/gif", 1 * MB, "proof_of_identity").accepted
    assert not validate_upload("letter.docx", "application/msword", 1 * MB, "proof_of_address").accepted


def test_rejection_message_states_reason():
    """Verifies: AC-014-04. Rejected uploads explain the reason in a clear validation message."""
    result = validate_upload("scan.gif", "image/gif", 1 * MB, "proof_of_identity")
    assert not result.accepted
    assert "PDF, JPG or PNG" in result.message


def test_filename_sanitized():
    """Path separators and control characters are stripped from client file names."""
    assert sanitize_filename("..\\..\\etc/pass\x00wd.pdf") == "passwd.pdf"
