from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.health import db_ping
from app.db.session import get_db

router = APIRouter(tags=["health"])


@router.get("/healthz")
def healthz() -> dict:
    # Liveness: app process is up.
    return {"status": "ok", "service": settings.app_name, "env": settings.app_env}


@router.get("/readyz")
def readyz(db: Session = Depends(get_db)) -> dict:
    # Readiness: required dependencies are reachable.
    db_ping(db)
    return {"status": "ready", "database": "ok"}
