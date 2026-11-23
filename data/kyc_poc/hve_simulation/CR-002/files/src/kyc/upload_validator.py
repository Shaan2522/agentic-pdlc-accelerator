"""Validation of uploaded KYC documents: category, file type and size."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePath

from kyc import config


@dataclass(frozen=True)
class ValidationResult:
    accepted: bool
    message: str = ""


def validate_upload(filename: str, content_type: str, size_bytes: int, category: str | None) -> ValidationResult:
    if category not in config.DOCUMENT_CATEGORIES:
        return ValidationResult(False, "Select a document category: Proof of Identity or Proof of Address.")
    extension = PurePath(filename).suffix.lower()
    if content_type not in config.ALLOWED_MIME_TYPES or extension not in config.ALLOWED_EXTENSIONS:
        return ValidationResult(False, "Only PDF, JPG or PNG documents are accepted.")
    if size_bytes > config.MAX_UPLOAD_SIZE_BYTES:
        limit_mb = config.MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)
        return ValidationResult(False, f"The file exceeds the maximum size of {limit_mb} MB.")
    return ValidationResult(True)


def sanitize_filename(name: str) -> str:
    name = PurePath(name.replace("\\", "/")).name
    return re.sub(r"[\x00-\x1f]", "", name)
