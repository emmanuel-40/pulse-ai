from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.rag_job import RagIndexJob, RagJobStatus
from app.services.rag import reindex_note_chunks
from app.services.resilience import backoff_delay

MAX_ATTEMPTS = 3


def enqueue_reindex(db: Session, *, limit: int = 200, force: bool = False) -> RagIndexJob:
    """Queue a reindex job. The endpoint returns immediately."""
    now = datetime.now(timezone.utc)
    job = RagIndexJob(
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


def get_reindex_job(db: Session, job_id: UUID) -> RagIndexJob | None:
    return db.get(RagIndexJob, job_id)


def _next_attempt_at(attempts: int) -> datetime:
    delay = backoff_delay(attempts, base=1.0, cap=60.0, jitter_ratio=0.25)
    return datetime.now(timezone.utc) + timedelta(seconds=delay)


def claim_next_job(db: Session) -> RagIndexJob | None:
    """Atomically claim one due job so multiple workers cannot process it twice."""
    now = datetime.now(timezone.utc)
    job = db.scalar(
        select(RagIndexJob)
        .where(
            RagIndexJob.status == RagJobStatus.pending,
            RagIndexJob.next_attempt_at <= now,
        )
        .order_by(RagIndexJob.requested_at)
        .limit(1)
    )
    if job is None:
        return None

    claim = (
        update(RagIndexJob)
        .where(
            RagIndexJob.id == job.id,
            RagIndexJob.status == RagJobStatus.pending,
            RagIndexJob.next_attempt_at <= now,
        )
        .values(
            status=RagJobStatus.processing,
            attempts=RagIndexJob.attempts + 1,
            started_at=now,
            last_error=None,
        )
        .execution_options(synchronize_session=False)
    )
    result = db.execute(claim)
    db.commit()
    if result.rowcount != 1:
        return None
    db.refresh(job)
    return job


def process_pending_reindex(db: Session) -> tuple[int, list[str]]:
    """Run due reindex jobs. Returns count processed and worker result labels."""
    processed = 0
    results: list[str] = []

    while True:
        job = claim_next_job(db)
        if job is None:
            break

        try:
            result = reindex_note_chunks(
                db,
                limit=job.note_limit,
                force=job.force,
                commit=False,
            )
            job.status = RagJobStatus.completed
            job.scanned_notes = result.scanned_notes
            job.indexed_notes = result.indexed_notes
            job.chunks_written = result.chunks_written
            job.finished_at = datetime.now(timezone.utc)
            job.last_error = None
            db.commit()
            processed += 1
            results.append("rag-reindex-completed")
        except Exception as exc:  # noqa: BLE001 - job failures must not stop the worker
            db.rollback()
            current = db.get(RagIndexJob, job.id)
            if current is None:
                continue
            current.last_error = str(exc)[:500]
            if current.attempts >= MAX_ATTEMPTS:
                current.status = RagJobStatus.failed
                current.finished_at = datetime.now(timezone.utc)
            else:
                current.status = RagJobStatus.pending
                current.next_attempt_at = _next_attempt_at(current.attempts)
                current.finished_at = None
            db.commit()
            results.append("rag-reindex-failed")

    return processed, results
