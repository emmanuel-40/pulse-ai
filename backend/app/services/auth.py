from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

import base64
import hashlib
import secrets

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models.refresh_token import RefreshToken
from app.models.user import User

ALGORITHM = settings.jwt_algorithm

# Reuse within this many seconds of a rotation counts as a lost race, not theft.
REFRESH_ROTATION_GRACE_SECONDS = 10.0


class RefreshTokenRace(Exception):
    """A concurrent request rotated this same refresh token moments ago."""


def _xor_bytes(data: bytes, key: bytes) -> bytes:
    if not key:
        return data
    return bytes(b ^ key[i % len(key)] for i, b in enumerate(data))


def _obfuscate_token(token: str) -> str:
    """Lightweight XOR obfuscation before storing in cookie (defense-in-depth, not encryption)."""
    raw = token.encode("utf-8")
    key = settings.token_xor_key.encode("utf-8")
    masked = _xor_bytes(raw, key)
    return base64.urlsafe_b64encode(masked).decode("ascii")


def _deobfuscate_token(value: str) -> str:
    key = settings.token_xor_key.encode("utf-8")
    try:
        raw = base64.urlsafe_b64decode(value.encode("ascii"))
        return _xor_bytes(raw, key).decode("utf-8")
    except Exception:
        # Backward-safe: allow plain JWT if cookie wasn't obfuscated.
        return value


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: UUID) -> str:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=settings.access_token_expire_minutes)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "typ": "access",
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str) -> UUID:
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated") from exc
    if payload.get("typ") not in (None, "access"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    subject = payload.get("sub")
    try:
        return UUID(str(subject))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated") from exc


def _cookie_kwargs(*, max_age: int) -> dict[str, Any]:
    return {
        "max_age": max_age,
        "httponly": True,
        "secure": settings.cookie_secure,
        "samesite": settings.cookie_samesite,
        "domain": settings.cookie_domain or None,
        "path": "/",
    }


def set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=_obfuscate_token(token),
        **_cookie_kwargs(max_age=settings.access_token_expire_minutes * 60),
    )


def clear_auth_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.auth_cookie_name,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        domain=settings.cookie_domain or None,
        path="/",
    )


def _refresh_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _refresh_expiry() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)


def issue_refresh_token(db: Session, *, user_id: UUID) -> str:
    raw = secrets.token_urlsafe(48)
    db.add(
        RefreshToken(
            user_id=user_id,
            token_hash=_refresh_hash(raw),
            expires_at=_refresh_expiry(),
        )
    )
    db.commit()
    return raw


def set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.refresh_cookie_name,
        value=_obfuscate_token(token),
        **_cookie_kwargs(max_age=settings.refresh_token_expire_days * 24 * 60 * 60),
    )


def clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.refresh_cookie_name,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        domain=settings.cookie_domain or None,
        path="/",
    )


def set_session_cookies(response: Response, *, access_token: str, refresh_token: str) -> None:
    set_auth_cookie(response, access_token)
    set_refresh_cookie(response, refresh_token)


def clear_session_cookies(response: Response) -> None:
    clear_auth_cookie(response)
    clear_refresh_cookie(response)


def _get_refresh_row(db: Session, raw_token: str) -> RefreshToken | None:
    return db.scalar(select(RefreshToken).where(RefreshToken.token_hash == _refresh_hash(raw_token)))


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _reject_reuse(db: Session, row: RefreshToken, now: datetime) -> None:
    """Decide what reusing an already-rotated token means. Always raises.

    Two tabs (or two in-flight XHRs) can legitimately refresh with the same
    cookie at the same instant. The loser of that race gets a 401, but only
    when the rotation is moments old do we call it benign: revoking the family
    there would log the winner out too, since its response already installed
    the replacement cookie. Replay long after the rotation is treated as
    theft, as before.
    """
    if row.replaced_by_hash is None:
        # Revoked without a successor (logout, password reset): just invalid.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    rotated_at = _aware(row.revoked_at) if row.revoked_at is not None else now
    if (now - rotated_at).total_seconds() <= REFRESH_ROTATION_GRACE_SECONDS:
        # Benign race: the winner's response already set the new cookie.
        raise RefreshTokenRace()
    # Reuse long after rotation suggests theft: kill the whole family.
    revoke_all_refresh_tokens(db, user_id=row.user_id)
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")


def rotate_refresh_token(db: Session, *, raw_token: str) -> tuple[User, str]:
    """Exchange a live refresh token for a new one, exactly once.

    The rotation is claimed with a conditional UPDATE: the WHERE clause only
    matches while the token is still live, so exactly one concurrent caller
    can win and a token can never be exchanged for two sessions.
    """
    row = _get_refresh_row(db, raw_token)
    now = datetime.now(timezone.utc)
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    if row.revoked_at is not None:
        _reject_reuse(db, row, now)
    if _aware(row.expires_at) <= now:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    user = db.scalar(select(User).where(User.id == row.user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    new_raw = secrets.token_urlsafe(48)
    claimed = db.execute(
        update(RefreshToken)
        .where(RefreshToken.id == row.id, RefreshToken.revoked_at.is_(None))
        .values(
            revoked_at=now,
            replaced_by_hash=_refresh_hash(new_raw),
            last_used_at=now,
        )
    ).rowcount
    if claimed != 1:
        db.rollback()
        current = db.scalar(select(RefreshToken).where(RefreshToken.id == row.id))
        if current is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
        _reject_reuse(db, current, now)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")  # pragma: no cover
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=_refresh_hash(new_raw),
            expires_at=_refresh_expiry(),
        )
    )
    db.commit()
    return user, new_raw


def revoke_refresh_token(db: Session, *, raw_token: str) -> None:
    row = _get_refresh_row(db, raw_token)
    if row is None or row.revoked_at is not None:
        return
    row.revoked_at = datetime.now(timezone.utc)
    row.last_used_at = row.revoked_at
    db.commit()


def revoke_all_refresh_tokens(db: Session, *, user_id: UUID) -> None:
    now = datetime.now(timezone.utc)
    rows = list(db.scalars(select(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))))
    for row in rows:
        row.revoked_at = now
    if rows:
        db.commit()


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(settings.auth_cookie_name)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    token = _deobfuscate_token(token)
    user_id = decode_access_token(token)
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    return user