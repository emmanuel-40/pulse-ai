from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone

import httpx

from app.core.config import settings
from app.services.auth import hash_password, verify_password
from app.services.limits import enforce_usage_limit

logger = logging.getLogger(__name__)


def generate_code() -> str:
    # 6-digit numeric code (easy to type). Not a link.
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_code(code: str) -> str:
    return hash_password(code)


def verify_code(code: str, code_hash: str | None) -> bool:
    if not code_hash:
        return False
    return verify_password(code, code_hash)


def is_expired(expires_at: datetime | None) -> bool:
    if expires_at is None:
        return True
    now = datetime.now(timezone.utc)
    exp = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=timezone.utc)
    return now >= exp


def can_resend(last_sent_at: datetime | None) -> bool:
    if last_sent_at is None:
        return True
    now = datetime.now(timezone.utc)
    sent = last_sent_at if last_sent_at.tzinfo else last_sent_at.replace(tzinfo=timezone.utc)
    return (now - sent).total_seconds() >= settings.email_code_resend_seconds


def expiry_time() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=settings.email_code_expire_minutes)


def _send_via_brevo(*, to_email: str, subject: str, text: str, html: str) -> None:
    if not settings.brevo_api_key or not settings.brevo_sender_email:
        # Dev-friendly fallback: do not fail the flow, log code for local use.
        logger.warning("BREVO not configured; email not sent. to=%s subject=%s body=%s", to_email, subject, text)
        return

    payload = {
        "sender": {"email": settings.brevo_sender_email, "name": settings.brevo_sender_name},
        "to": [{"email": to_email}],
        "subject": subject,
        "textContent": text,
        "htmlContent": html,
    }
    headers = {"api-key": settings.brevo_api_key, "accept": "application/json", "content-type": "application/json"}
    try:
        with httpx.Client(timeout=10.0) as client:
            res = client.post("https://api.brevo.com/v3/smtp/email", json=payload, headers=headers)
    except Exception as exc:
        logger.error("Brevo send error: %s", exc.__class__.__name__)
        raise RuntimeError("Failed to send email") from exc
    if res.status_code >= 400:
        logger.error("Brevo send failed status=%s body=%s", res.status_code, res.text[:500])
        raise RuntimeError("Failed to send email")


def _enforce_email_quota(cache, email: str) -> None:
    enforce_usage_limit(
        cache,
        action="email codes",
        user_limit=settings.daily_email_limit,
        global_limit=settings.daily_email_global_limit,
        identity=email.lower().strip(),
    )


def send_verification_code(email: str, code: str, *, cache=None) -> None:
    if cache is not None:
        _enforce_email_quota(cache, email)
    subject = "Your PulseAI verification code"
    text = (
        f"Your PulseAI verification code is: {code}\n\n"
        f"This code expires in {settings.email_code_expire_minutes} minutes.\n"
        "If you did not create this account, you can ignore this email."
    )
    html = f"""
    <div style="font-family:Arial,sans-serif;line-height:1.5">
      <h2>Verify your PulseAI email</h2>
      <p>Use this code to verify your account:</p>
      <p style="font-size:28px;font-weight:700;letter-spacing:4px">{code}</p>
      <p>This code expires in {settings.email_code_expire_minutes} minutes.</p>
      <p>If you did not create this account, you can ignore this email.</p>
    </div>
    """
    _send_via_brevo(to_email=email, subject=subject, text=text, html=html)


def send_password_reset_code(email: str, code: str, *, cache=None) -> None:
    if cache is not None:
        _enforce_email_quota(cache, email)
    subject = "Your PulseAI password reset code"
    text = (
        f"Your PulseAI password reset code is: {code}\n\n"
        f"This code expires in {settings.email_code_expire_minutes} minutes.\n"
        "If you did not request a password reset, you can ignore this email."
    )
    html = f"""
    <div style="font-family:Arial,sans-serif;line-height:1.5">
      <h2>Reset your PulseAI password</h2>
      <p>Use this code to reset your password:</p>
      <p style="font-size:28px;font-weight:700;letter-spacing:4px">{code}</p>
      <p>This code expires in {settings.email_code_expire_minutes} minutes.</p>
      <p>If you did not request this, you can ignore this email.</p>
    </div>
    """
    _send_via_brevo(to_email=email, subject=subject, text=text, html=html)

