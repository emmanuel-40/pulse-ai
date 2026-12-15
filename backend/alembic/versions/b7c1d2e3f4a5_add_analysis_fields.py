"""add analysis fields

Revision ID: b7c1d2e3f4a5
Revises: 9d2f4a1c7b60
Create Date: 2026-12-15 14:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b7c1d2e3f4a5"
down_revision: str | Sequence[str] | None = "9d2f4a1c7b60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "note_analyses",
        sa.Column("action_items", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "note_analyses",
        sa.Column("category", sa.String(length=50), nullable=False, server_default="general"),
    )


def downgrade() -> None:
    op.drop_column("note_analyses", "category")
    op.drop_column("note_analyses", "action_items")
