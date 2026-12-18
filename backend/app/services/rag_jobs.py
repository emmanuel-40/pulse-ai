from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.rag_job import RagIndexJob, RagJobStatus
from app.services.rag import reindex_note_chunks
from app.services.resilience import backoff_delay

MAX_ATTEMPTS = 3


def enqueue_reindex(
    db: Session,
    *,
    owner_id: UUID,
    limit: int = 200,
    force: bool = False,
) -> RagIndexJob:
    """Queue a reindex job. The endpoint returns immediately."""
    now = datetime.now(timezone.utc)
    job = RagIndexJob(
        owner_id=owner_id,
        status=RagJobStatus.pending,
        note_limit=max(1, min(limit, 1000)),
        force=bool(force),
        attempts=0,
        next_attempt_at=now,
        requested_at=now,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def get_reindex_job(db: Session, job_id: UUID, *, owner_id: UUID) -> RagIndexJob | None:
    job = db.get(RagIndexJob, job_id)
    if job is None or job.owner_id != owner_id:
        return None
    return job


def _next_attempt_at(attempts: int) -> datetime:
    delay = backoff_delay(attempts, base=1.0, cap=60.0, jitter_ratio=0.25)
    return datetime.now(timezone.utc) + timedelta(seconds=delay)


def claim_next_job(db: Session) -> RagIndexJob | None:
    """Atomically claim one due pending job (Postgres SKIP LOCKED)."""
    now = datetime.now(timezone.utc)
    stmt = (
        select(RagIndexJob)
        .where(
            RagIndexJob.status == RagJobStatus.pending,
            RagIndexJob.next_attempt_at <= now,
        )
        .order_by(RagIndexJob.requested_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = db.scalar(stmt)
    if job is None:
        return None
    job.status = RagJobStatus.processing
    job.attempts += 1
    job.started_at = now
    job.finished_at = None
    job.error = None
    db.commit()
    db.refresh(job)
    return job


def process_pending_reindex(db: Session, *, max_jobs: int = 1) -> tuple[int, list[dict[str, object]]]:
    """Worker entrypoint: process queued reindex jobs with retry/backoff."""
    processed = 0
    results: list[dict[str, object]] = []

    for _ in range(max(0, max_jobs)):
        job = claim_next_job(db)
        if job is None:
            break
        processed += 1
        try:
            result = reindex_note_chunks(db, owner_id=job.owner_id, limit=job.note_limit, force=job.force)
            db.execute(
                update(RagIndexJob)
                .where(RagIndexJob.id == job.id)
                .values(
                    status=RagJobStatus.completed,
                    finished_at=datetime.now(timezone.utc),
                    scanned_notes=result.scanned_notes,
                    indexed_notes=result.indexed_notes,
                    chunks_written=result.chunks_written,
                    error=None,
                )
            )
            db.commit()
            results.append(
                {
                    "job_id": str(job.id),
                    "status": "completed",
                    "owner_id": str(job.owner_id),
                    "scanned_notes": result.scanned_notes,
                    "indexed_notes": result.indexed_notes,
                    "chunks_written": result.chunks_written,
                }
            )
        except Exception as exc:
            terminal = job.attempts >= MAX_ATTEMPTS
            db.execute(
                update(RagIndexJob)
                .where(RagIndexJob.id == job.id)
                .values(
                    status=RagJobStatus.failed if terminal else RagJobStatus.pending,
                    finished_at=datetime.now(timezone.utc) if terminal else None,
                    next_attempt_at=datetime.now(timezone.utc) if terminal else _next_attempt_at(job.attempts),
                    error=str(exc)[:2000],
                )
            )
            db.commit()
            results.append(
                {
                    "job_id": str(job.id),
                    "status": "failed" if terminal else "retry_scheduled",
                    "error": str(exc),
                    "attempts": job.attempts,
                }
            )

    return processed, results
