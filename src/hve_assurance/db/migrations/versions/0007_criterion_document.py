"""criterion source document

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-23

Backfill for existing rows, oldest version first: a criterion carried unchanged into a change-request version
(same text and lines as in the previous version) inherits the previous version's document; every other
criterion gets its own version's document (the behaviour before this migration).
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0007'
down_revision: str | None = '0006'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('acceptance_criteria', schema=None) as batch_op:
        batch_op.add_column(sa.Column('src_document', sa.Text(), nullable=True))
    if not op.get_context().as_sql:          # data backfill needs a live connection (not offline SQL rendering)
        _backfill(op.get_bind())


def _backfill(bind) -> None:
    md = sa.MetaData()
    rv = sa.Table('requirement_versions', md, autoload_with=bind)
    ac = sa.Table('acceptance_criteria', md, autoload_with=bind)
    versions = bind.execute(sa.select(rv.c.id, rv.c.project_id, rv.c.requirement_id, rv.c.version, rv.c.src_document,
                                      rv.c.change_request_id).order_by(rv.c.version)).all()
    by_key = {(v.project_id, v.requirement_id, v.version): v for v in versions}
    resolved: dict[int, dict[str, tuple]] = {}        # version row id -> criterion id -> (text, start, end, document)
    for v in versions:
        prev = by_key.get((v.project_id, v.requirement_id, v.version - 1)) if v.change_request_id else None
        before = resolved.get(prev.id, {}) if prev else {}
        out = {}
        for c in bind.execute(sa.select(ac.c.id, ac.c.criterion_id, ac.c.text, ac.c.src_line_start, ac.c.src_line_end,
                                        ac.c.src_document).where(ac.c.requirement_version_id == v.id)).all():
            doc = c.src_document
            if doc is None:
                old = before.get(c.criterion_id)
                same = old is not None and (old[0], old[1], old[2]) == (c.text, c.src_line_start, c.src_line_end)
                doc = old[3] if same else v.src_document
                bind.execute(ac.update().where(ac.c.id == c.id).values(src_document=doc))
            out[c.criterion_id] = (c.text, c.src_line_start, c.src_line_end, doc)
        resolved[v.id] = out


def downgrade() -> None:
    with op.batch_alter_table('acceptance_criteria', schema=None) as batch_op:
        batch_op.drop_column('src_document')
