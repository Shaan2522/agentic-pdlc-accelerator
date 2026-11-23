"""Data migrations: 0007 backfills each criterion's own source document."""

import sqlalchemy as sa

from hve_assurance.db.session import upgrade


def test_0007_backfills_criterion_documents(tmp_path):
    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    upgrade(url, "0006")
    eng = sa.create_engine(url)
    now = "2026-11-20 00:00:00"
    with eng.begin() as c:
        c.execute(sa.text("INSERT INTO projects (id, name, dataset_path, created_at) VALUES ('P', 'P', 'd', :t)"), {"t": now})
        cols = ("project_id, requirement_id, version, statement, req_type, classification, confidence, review_status, "
                "content_hash, is_current, src_document, src_line_start, warnings, change_request_id, created_at")
        for vid, ver, doc, cr in [(1, 1, "brd/b.md", None), (2, 2, "change_requests/CR-9.md", "CR-9")]:
            c.execute(sa.text(f"INSERT INTO requirement_versions (id, {cols}) VALUES (:id, 'P', 'R-1', :v, 's', "
                              f"'functional', 'explicit', 1.0, 'proposed', 'h', :cur, :doc, 3, '[]', :cr, :t)"),
                      {"id": vid, "v": ver, "cur": ver == 2, "doc": doc, "cr": cr, "t": now})
        rows = [(1, "AC-1", "same text", 10), (1, "AC-2", "old text", 11),
                (2, "AC-1", "same text", 10), (2, "AC-2", "new text", 7)]
        for vid, cid, text, line in rows:
            c.execute(sa.text("INSERT INTO acceptance_criteria (requirement_version_id, criterion_id, text, kind, origin, "
                              "classification, review_status, src_line_start, src_line_end, warnings) VALUES "
                              "(:v, :c, :t, 'positive', 'source', 'explicit', 'proposed', :l, :l, '[]')"),
                      {"v": vid, "c": cid, "t": text, "l": line})
    upgrade(url, "0007")
    with eng.connect() as c:
        got = {(r[0], r[1]): r[2] for r in c.execute(sa.text(
            "SELECT requirement_version_id, criterion_id, src_document FROM acceptance_criteria"))}
    assert got == {(1, "AC-1"): "brd/b.md", (1, "AC-2"): "brd/b.md",
                   (2, "AC-1"): "brd/b.md",                       # carried unchanged: still the BRD
                   (2, "AC-2"): "change_requests/CR-9.md"}        # changed by the CR
