from __future__ import annotations

import threading
import time

from app.core.config import settings
from app.db.session import SessionLocal
from app.services.broker import build_broker
from app.services.cache import get_cache
from app.services.outbox import publish_pending
from app.services.processing import process_event, recover_stuck_notes
from app.services.rag_jobs import process_pending_reindex

# One consume batch per cycle; publish_pending may publish no more than this.
CYCLE_BATCH_SIZE = 20


def run_once() -> tuple[int, list[str]]:
    """One demo poll cycle, run inside the web process.

    Intended for free-tier hosting where a separate always-on worker is not
    available. It reuses the same outbox, broker abstraction, and processing
    code as the standalone worker.

    The in-memory broker is created fresh (and thrown away) on every cycle, so
    an event that is published but not consumed within the same cycle is lost -
    the outbox already marked it published. That is why publishing and
    consuming share CYCLE_BATCH_SIZE; with Kafka it is just the batch size.
    """
    broker = build_broker()
    cache = get_cache()
    db = SessionLocal()
    try:
        recovered = recover_stuck_notes(db, cache)
        _, rag_results = process_pending_reindex(db)
        published = publish_pending(db, broker, limit=CYCLE_BATCH_SIZE)
        messages = broker.consume(
            settings.kafka_notes_topic,
            settings.kafka_consumer_group,
            max_messages=CYCLE_BATCH_SIZE,
            timeout_ms=250,
        )

        results: list[str] = [str(item) for item in rag_results]
        if recovered:
            results.append(f"recovered={recovered}")
        for message in messages:
            results.append(process_event(db, message, broker, cache))
            broker.ack(message)
        return published, results
    finally:
        db.close()
        broker.close()


class InProcessWorker:
    """Small daemon poller for free-tier demos (no separate worker service)."""

    def __init__(self, interval: float | None = None) -> None:
        self.interval = interval or settings.inprocess_worker_interval_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return

        def loop() -> None:
            while not self._stop.is_set():
                try:
                    run_once()
                except Exception:  # noqa: BLE001 - poller must never kill the web app
                    pass
                self._stop.wait(max(0.2, self.interval))

        self._thread = threading.Thread(target=loop, name="pulseai-inprocess-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
