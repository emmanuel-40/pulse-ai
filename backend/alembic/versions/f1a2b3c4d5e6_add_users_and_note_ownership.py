"""add users and note ownership

Revision ID: f1a2b3c4d5e6
Revises: e5f6a7b8c9d0
Create Date: 2026-12-19 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f1a2b3c4d5e6"
down_revision: str | Sequence[str] | None = "e5f6a7b8c9d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)

    # Existing local demo rows have no owner. Remove them before adding NOT NULL owner_id.
    op.execute("DELETE FROM note_chunks")
    op.execute("DELETE FROM note_analyses")
    op.execute("DELETE FROM processed_events")
    op.execute("DELETE FROM outbox_events")
    op.execute("DELETE FROM idempotency_keys")
    op.execute("DELETE FROM notes")
    op.execute("DELETE FROM rag_index_jobs")

    op.add_column("notes", sa.Column("owner_id", sa.Uuid(), nullable=False))
    op.create_index("ix_notes_owner_id", "notes", ["owner_id"], unique=False)
    op.create_foreign_key("fk_notes_owner_id_users", "notes", "users", ["owner_id"], ["id"], ondelete="CASCADE")

    # Re-scope idempotency keys to owner (recreate table; old rows deleted).
    op.drop_index("ix_idempotency_keys_note_id", table_name="idempotency_keys")
    op.drop_table("idempotency_keys")
    op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("note_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["note_id"], ["notes.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "key", name="uq_idempotency_owner_key"),
    )
    op.create_index("ix_idempotency_keys_owner_id", "idempotency_keys", ["owner_id"], unique=False)
    op.create_index("ix_idempotency_keys_key", "idempotency_keys", ["key"], unique=False)
    op.create_index("ix_idempotency_keys_note_id", "idempotency_keys", ["note_id"], unique=False)

    # Scope reindex jobs to owner.
    op.add_column("rag_index_jobs", sa.Column("owner_id", sa.Uuid(), nullable=False))
    op.create_index("ix_rag_index_jobs_owner_id", "rag_index_jobs", ["owner_id"], unique=False)
    op.create_foreign_key(
        "fk_rag_index_jobs_owner_id_users",
        "rag_index_jobs",
        "users",
        ["owner_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint("fk_rag_index_jobs_owner_id_users", "rag_index_jobs", type_="foreignkey")
    op.drop_index("ix_rag_index_jobs_owner_id", table_name="rag_index_jobs")
    op.drop_column("rag_index_jobs", "owner_id")

    op.drop_index("ix_idempotency_keys_note_id", table_name="idempotency_keys")
    op.drop_index("ix_idempotency_keys_key", table_name="idempotency_keys")
    op.drop_index("ix_idempotency_keys_owner_id", table_name="idempotency_keys")
    op.drop_table("idempotency_keys")
    op.create_table(
        "idempotency_keys",
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("note_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["note_id"], ["notes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_index("ix_idempotency_keys_note_id", "idempotency_keys", ["note_id"], unique=False)

    op.drop_constraint("fk_notes_owner_id_users", "notes", type_="foreignkey")
    op.drop_index("ix_notes_owner_id", table_name="notes")
    op.drop_column("notes", "owner_id")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
