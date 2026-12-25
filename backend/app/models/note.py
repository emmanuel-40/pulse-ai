import enum
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base

if TYPE_CHECKING:
    from app.models.note_analysis import NoteAnalysis
    from app.models.note_chunk import NoteChunk
    from app.models.user import User


class NoteStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    completed = "completed"
    failed = "failed"


ALLOWED_TRANSITIONS: dict[NoteStatus, set[NoteStatus]] = {
    NoteStatus.pending: {NoteStatus.processing, NoteStatus.failed},
    NoteStatus.processing: {NoteStatus.completed, NoteStatus.failed},
}


class Note(Base):
    __tablename__ = "notes"
    __table_args__ = (
        # Supports list_notes(owner_id, order by created_at desc) without extra sorting.
        Index("ix_notes_owner_id_created_at", "owner_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_type: Mapped[str] = mapped_column(String(20), nullable=False, default="text")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[NoteStatus] = mapped_column(
        Enum(NoteStatus, name="note_status", native_enum=False),
        nullable=False,
        default=NoteStatus.pending,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    owner: Mapped["User"] = relationship(back_populates="notes")
    analysis: Mapped["NoteAnalysis | None"] = relationship(
        back_populates="note",
        uselist=False,
        cascade="all, delete-orphan",
    )
    chunks: Mapped[list["NoteChunk"]] = relationship(
        back_populates="note",
        cascade="all, delete-orphan",
    )
