import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import settings
from app.db.session import SessionLocal
from app.services.broker import build_broker
from app.services.cache import get_cache
from app.services.outbox import publish_pending
from app.services.processing import process_event, recover_stuck_notes
from app.services.rag_jobs import process_pending_reindex


def run_once(broker, cache) -> tuple[int, list[str]]:
    db = SessionLocal()
    try:
        recovered = recover_stuck_notes(db, cache)
        _, rag_results = process_pending_reindex(db)
        published = publish_pending(db, broker)
        messages = broker.consume(
            settings.kafka_notes_topic,
            settings.kafka_consumer_group,
            max_messages=20,
            timeout_ms=250,
        )

        results: list[str] = list(rag_results)
        if recovered:
            results.append(f"recovered={recovered}")
        for message in messages:
            result = process_event(db, message, broker, cache)
            broker.ack(message)
            results.append(result)
        return published, results
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="PulseAI outbox publisher and event worker")
    parser.add_argument("--once", action="store_true", help="Run one poll cycle and exit")
    parser.add_argument("--interval", type=float, default=0.25, help="Seconds between poll cycles")
    args = parser.parse_args()

    broker = build_broker()
    cache = get_cache()

    try:
        while True:
            published, results = run_once(broker, cache)
            if published or results:
                print(f"published={published} processed={results}")

            if args.once:
                break
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("worker stopped")
    finally:
        broker.close()


if __name__ == "__main__":
    main()
