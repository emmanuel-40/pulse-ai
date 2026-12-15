from sqlalchemy import text
from sqlalchemy.orm import Session


def db_ping(db: Session) -> bool:
    db.execute(text("SELECT 1"))
    return True
