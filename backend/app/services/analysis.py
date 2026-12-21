from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.note_analysis import NoteAnalysis


def get_note_analysis(db: Session, note_id) -> NoteAnalysis | None:
    return db.scalar(select(NoteAnalysis).where(NoteAnalysis.note_id == note_id))


def upsert_note_analysis(db: Session, note_id, analysis: dict) -> NoteAnalysis:
    row = get_note_analysis(db, note_id)
    model_version = str(analysis.get("model_version", "unknown"))[:50]
    if row is None:
        row = NoteAnalysis(
            note_id=note_id,
            summary=str(analysis.get("summary", "")),
            action_items=list(analysis.get("action_items", []) or []),
            keywords=list(analysis.get("keywords", []) or []),
            category=str(analysis.get("category", "general")),
            model_version=model_version,
        )
        db.add(row)
    else:
        row.summary = str(analysis.get("summary", ""))
        row.action_items = list(analysis.get("action_items", []) or [])
        row.keywords = list(analysis.get("keywords", []) or [])
        row.category = str(analysis.get("category", "general"))
        row.model_version = model_version
    db.flush()
    return row
