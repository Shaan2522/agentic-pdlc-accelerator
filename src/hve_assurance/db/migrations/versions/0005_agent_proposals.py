"""agent proposals

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-20
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0005'
down_revision: str | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONT = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')


def upgrade() -> None:
    op.create_table('agent_proposals',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('project_id', sa.String(length=64), nullable=False),
    sa.Column('agent_run_id', sa.String(length=32), nullable=True),
    sa.Column('agent', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=32), nullable=False),
    sa.Column('subject_key', sa.String(length=400), nullable=False),
    sa.Column('title', sa.Text(), nullable=False),
    sa.Column('verdict', sa.String(length=32), nullable=False),
    sa.Column('verified', sa.Boolean(), nullable=False),
    sa.Column('payload', JSONT, nullable=False),
    sa.Column('content_hash', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('decided_by', sa.String(length=100), nullable=True),
    sa.Column('decided_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('active', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['agent_run_id'], ['agent_runs.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'kind', 'subject_key')
    )
    with op.batch_alter_table('agent_proposals', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_agent_proposals_kind'), ['kind'], unique=False)
        batch_op.create_index(batch_op.f('ix_agent_proposals_project_id'), ['project_id'], unique=False)


def downgrade() -> None:
    with op.batch_alter_table('agent_proposals', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_agent_proposals_project_id'))
        batch_op.drop_index(batch_op.f('ix_agent_proposals_kind'))
    op.drop_table('agent_proposals')
