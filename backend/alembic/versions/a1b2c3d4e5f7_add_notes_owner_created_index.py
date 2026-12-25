"""add notes owner created_at index

Revision ID: a1b2c3d4e5f7
Revises: f1a2b3c4d5e6
Create Date: 2026-12-25 16:30:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a1b2c3d4e5f7"
down_revision: str | Sequence[str] | None = "f1a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_notes_owner_id_created_at", "notes", ["owner_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_notes_owner_id_created_at", table_name="notes")
