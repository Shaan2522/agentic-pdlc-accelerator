"""Upload limits and storage settings for KYC documents."""

MAX_UPLOAD_SIZE_BYTES = 5 * 1024 * 1024
ALLOWED_MIME_TYPES = frozenset({"application/pdf"})
ALLOWED_EXTENSIONS = frozenset({".pdf"})
DOCUMENT_CATEGORIES = frozenset({"proof_of_identity", "proof_of_address"})
STORAGE_ENCRYPTION = "AES256"
