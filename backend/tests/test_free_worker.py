from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.models.note import NoteStatus
from app.schemas.note import NoteCreate
from app.services.broker import InMemoryBroker
from app.services.free_worker import run_once
from app.services.notes import create_note


def test_inprocess_worker_processes_outbox(db_session, cache, monkeypatch, user) -> None:
    monkeypatch.setattr(settings, "rag_enabled", False)
    factory = sessionmaker(bind=db_session.get_bind(), autoflush=False, future=True)
    monkeypatch.setattr("app.services.free_worker.SessionLocal", factory)
    monkeypatch.setattr("app.services.free_worker.get_cache", lambda: cache)
    monkeypatch.setattr("app.services.free_worker.build_broker", lambda: InMemoryBroker())

    note = create_note(
        db_session,
        NoteCreate(title="Free tier", content="Meeting tomorrow at 7am.", source_type="text"),
        "idem-free-worker-0001",
        owner_id=user.id,
        cache=cache,
    )
    db_session.commit()

    published, results = run_once()
    assert published >= 1
    assert results

    db_session.expire_all()
    refreshed = db_session.get(type(note), note.id)
    assert refreshed is not None
    assert refreshed.status in {NoteStatus.processing, NoteStatus.completed}
