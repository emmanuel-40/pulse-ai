from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


# pool_pre_ping avoids stale connections after DB restarts/network hiccups.
engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)


@event.listens_for(engine, "connect")
def _set_statement_timeout(dbapi_connection, _connection_record) -> None:
    """Bound every Postgres query so a slow query cannot hang a request."""
    timeout_ms = max(1, int(settings.db_statement_timeout_seconds)) * 1000
    with dbapi_connection.cursor() as cursor:
        cursor.execute(f"SET statement_timeout TO {timeout_ms}")


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
