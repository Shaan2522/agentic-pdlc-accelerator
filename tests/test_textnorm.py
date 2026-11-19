from hve_assurance.textnorm import find_quote, normalize

SOURCE = """# 4 Upload

## 4.2 Document Upload

The customer shall upload “KYC” documents in **PDF** format,
with a maximum size of 5 MB per file — larger files are
rejected.
"""


def test_normalize_smart_quotes_dashes_case_and_whitespace():
    assert normalize("The “KYC”  File—Upload\n next") == 'the "kyc" file-upload next'


def test_quote_found_across_wrapped_lines_returns_original_span():
    quote = 'The customer shall upload "KYC" documents in PDF format, with a maximum size of 5 MB per file'
    assert find_quote(SOURCE, quote) == (5, 6)


def test_quote_spanning_three_lines():
    assert find_quote(SOURCE, "with a maximum size of 5 MB per file - larger files are rejected.") == (6, 7)


def test_case_insensitive_and_markdown_emphasis_ignored():
    assert find_quote(SOURCE, "DOCUMENTS IN PDF FORMAT") == (5, 5)


def test_missing_quote_returns_none():
    assert find_quote(SOURCE, "The customer may upload JPG files") is None
    assert find_quote(SOURCE, "   ") is None
