"""add note chunks for pgvector rag

Revision ID: c1a2b3d4e5f6
Revises: b7c1d2e3f4a5
Create Date: 2026-12-17 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision: str = "c1a2b3d4e5f6"
down_revision: str | Sequence[str] | None = "b7c1d2e3f4a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EMBEDDING_DIMENSIONS = 384


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "note_chunks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("note_id", sa.Uuid(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["note_id"], ["notes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_note_chunks_note_id"), "note_chunks", ["note_id"], unique=False)
    op.create_index(
        "ix_note_chunks_note_id_chunk_index",
        "note_chunks",
        ["note_id", "chunk_index"],
        unique=True,
    )
    op.execute(
        "CREATE INDEX ix_note_chunks_embedding_hnsw ON note_chunks "
        "USING hnsw (embedding vector_cosine_ops) "
        "WITH (m = 16, ef_construction = 64)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_note_chunks_embedding_hnsw")
    op.drop_index("ix_note_chunks_note_id_chunk_index", table_name="note_chunks")
    op.drop_index(op.f("ix_note_chunks_note_id"), table_name="note_chunks")
    op.drop_table("note_chunks")
    # Keep the vector extension in place; other objects may depend on it.
