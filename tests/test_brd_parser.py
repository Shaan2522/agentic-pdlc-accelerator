from hve_assurance.ingest.brd_parser import parse_markdown

SAMPLE = """# Title

## 1. Intro

First paragraph line one
continues here.

- item one
  wrapped item
- item two

| a | b |
|---|---|

> a quote

### 1.1 Sub

Sub paragraph.

## 2. Next

Done.
"""


def test_blocks_and_spans():
    doc = parse_markdown(SAMPLE, "x.md")
    kinds = [(b.kind, b.line_start, b.line_end, b.section) for b in doc.blocks]
    assert kinds == [
        ("paragraph", 5, 6, "1. Intro"),
        ("list_item", 8, 9, "1. Intro"),
        ("list_item", 10, 10, "1. Intro"),
        ("table", 12, 13, "1. Intro"),
        ("quote", 15, 15, "1. Intro"),
        ("paragraph", 19, 19, "1.1 Sub"),
        ("paragraph", 23, 23, "2. Next"),
    ]
    assert doc.blocks[0].text == "First paragraph line one continues here."
    assert doc.blocks[1].text == "item one wrapped item"


def test_sections_nesting_and_section_at():
    doc = parse_markdown(SAMPLE, "x.md")
    by_title = {s.title: s for s in doc.sections}
    assert by_title["1. Intro"].line_end == 20
    assert by_title["1.1 Sub"].path == ("Title", "1. Intro", "1.1 Sub")
    assert doc.section_at(19).title == "1.1 Sub"
    assert doc.section_at(6).title == "1. Intro"
    assert doc.section_at(23).title == "2. Next"


def test_real_brd_parses(brd_doc):
    assert brd_doc.path == "brd/KYC_BRD_v1.md"
    assert brd_doc.content_hash.startswith("sha256:")
    assert any(s.title == "4.3 Document Upload" for s in brd_doc.sections)
