from kyc import config
from kyc.upload_validator import sanitize_filename, validate_upload

MB = 1024 * 1024


def test_valid_pdf_accepted():
    """Verifies: AC-014-01. A small, valid PDF is accepted."""
    assert validate_upload("passport.pdf", "application/pdf", 1 * MB, "proof_of_identity").accepted


def test_pdf_at_exact_limit_accepted():
    """A PDF of exactly the maximum allowed size is accepted."""
    result = validate_upload("statement.pdf", "application/pdf", config.MAX_UPLOAD_SIZE_BYTES, "proof_of_address")
    assert result.accepted


def test_oversized_pdf_rejected():
    """A PDF larger than the maximum size is rejected."""
    result = validate_upload("statement.pdf", "application/pdf", 5 * MB + 1, "proof_of_address")
    assert not result.accepted


def test_non_pdf_rejected():
    """Verifies: AC-014-03."""
    assert not validate_upload("photo.jpg", "image/jpeg", 1 * MB, "proof_of_identity").accepted


def test_rejection_message_states_reason():
    """Rejected uploads explain the reason in a clear validation message."""
    result = validate_upload("photo.png", "image/png", 1 * MB, "proof_of_identity")
    assert not result.accepted
    assert "PDF" in result.message


def test_filename_sanitized():
    """Path separators and control characters are stripped from client file names."""
    assert sanitize_filename("..\\..\\etc/pass\x00wd.pdf") == "passwd.pdf"
