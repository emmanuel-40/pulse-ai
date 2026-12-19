"""add error column to rag index jobs

Revision ID: a2b3c4d5e6f7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-19 21:20:00.000000

The RagIndexJob model reads ``error``; older migrations created
``last_error``/``error_detail`` instead. Add the expected column and keep
the legacy columns for safety.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a2b3c4d5e6f7"
down_revision: str | Sequence[str] | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _columns() -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns("rag_index_jobs")}


def upgrade() -> None:
    columns = _columns()
    if "error" not in columns:
        op.add_column("rag_index_jobs", sa.Column("error", sa.Text(), nullable=True))
    if "error_detail" in columns:
        op.execute(
            "UPDATE rag_index_jobs SET error = error_detail "
            "WHERE error IS NULL AND error_detail IS NOT NULL"
        )


def downgrade() -> None:
    if "error" in _columns():
        op.drop_column("rag_index_jobs", "error")
