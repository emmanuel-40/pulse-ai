from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.health import db_ping
from app.db.session import get_db
from app.services.cache import get_cache

router = APIRouter(tags=["health"])


def _liveness_ping() -> None:
    # Best-effort Redis PING counts as activity so uptime checks keep free-tier
    # Upstash databases from archiving. Never fail liveness if Redis is down;
    # /readyz covers dependencies.
    try:
        get_cache().ping()
    except Exception:  # noqa: BLE001 - liveness must not depend on the cache
        pass


@router.get("/healthz")
def healthz() -> dict:
    # Liveness: app process is up.
    _liveness_ping()
    return {"status": "ok", "service": settings.app_name, "env": settings.app_env}


@router.head("/healthz")
def healthz_head() -> Response:
    # UptimeRobot's free HTTP(S) monitor uses HEAD by default.
    _liveness_ping()
    return Response(status_code=200)


@router.get("/readyz")
def readyz(db: Session = Depends(get_db)) -> dict:
    # Readiness: required dependencies are reachable.
    db_ping(db)
    return {"status": "ready", "database": "ok"}
