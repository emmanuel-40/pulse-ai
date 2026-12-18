"""add rag index jobs

Revision ID: e5f6a7b8c9d0
Revises: c1a2b3d4e5f6
Create Date: 2026-12-18 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e5f6a7b8c9d0"
down_revision: str | Sequence[str] | None = "c1a2b3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "rag_index_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "processing",
                "completed",
                "failed",
                name="rag_job_status",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("note_limit", sa.Integer(), nullable=False),
        sa.Column("force", sa.Boolean(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scanned_notes", sa.Integer(), nullable=False),
        sa.Column("indexed_notes", sa.Integer(), nullable=False),
        sa.Column("chunks_written", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(500), nullable=True),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_rag_index_jobs_status_next_attempt_at",
        "rag_index_jobs",
        ["status", "next_attempt_at"],
        unique=False,
    )
    op.create_index("ix_rag_index_jobs_requested_at", "rag_index_jobs", ["requested_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_rag_index_jobs_requested_at", table_name="rag_index_jobs")
    op.drop_index("ix_rag_index_jobs_status_next_attempt_at", table_name="rag_index_jobs")
    op.drop_table("rag_index_jobs")
