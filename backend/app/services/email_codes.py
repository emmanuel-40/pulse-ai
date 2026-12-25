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


def _code_email_html(*, title: str, intro: str, code: str, outro: str) -> str:
    app_url = (settings.frontend_url or "").rstrip("/")
    button = (
        f'<p style="margin:20px 0 0"><a href="{app_url}" style="display:inline-block;background:#7c3aed;color:#ffffff;text-decoration:none;padding:12px 18px;border-radius:10px;font-weight:600">Open PulseAI</a></p>'
        if app_url
        else ""
    )
    return f"""
    <div style="margin:0;padding:24px;background:#0b1220;font-family:Arial,sans-serif;color:#e5e7eb;">
      <div style="max-width:560px;margin:0 auto;background:#111827;border:1px solid #263041;border-radius:16px;padding:28px;">
        <p style="margin:0 0 8px;font-size:12px;letter-spacing:1.2px;text-transform:uppercase;color:#a78bfa;font-weight:700">PulseAI</p>
        <h2 style="margin:0 0 12px;font-size:24px;line-height:1.3;color:#f9fafb;">{title}</h2>
        <p style="margin:0 0 18px;font-size:15px;line-height:1.6;color:#cbd5e1;">{intro}</p>
        <p style="margin:0 0 8px;font-size:13px;color:#94a3b8;">Your code (tap and hold to copy):</p>
        <div style="margin:0 0 18px;padding:18px 16px;background:#0f172a;border:1px solid #334155;border-radius:12px;text-align:center;">
          <span style="display:inline-block;font-size:32px;line-height:1.2;font-weight:800;letter-spacing:8px;color:#f8fafc;font-family:Consolas,Monaco,'Courier New',monospace;user-select:all;-webkit-user-select:all;">{code}</span>
        </div>
        <p style="margin:0;font-size:14px;line-height:1.6;color:#cbd5e1;">This code expires in {settings.email_code_expire_minutes} minutes.</p>
        <p style="margin:12px 0 0;font-size:14px;line-height:1.6;color:#94a3b8;">{outro}</p>
        {button}
      </div>
    </div>
    """


def send_verification_code(email: str, code: str, *, cache=None) -> None:
    if cache is not None:
        _enforce_email_quota(cache, email)
    subject = "Your PulseAI verification code"
    text = (
        f"Your PulseAI verification code is: {code}\n\n"
        f"This code expires in {settings.email_code_expire_minutes} minutes.\n"
        "If you did not create this account, you can ignore this email."
    )
    html = _code_email_html(
        title="Verify your email",
        intro="Use this code to verify your PulseAI account.",
        code=code,
        outro="If you did not create this account, you can ignore this email.",
    )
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
    html = _code_email_html(
        title="Reset your password",
        intro="Use this code to reset your PulseAI password.",
        code=code,
        outro="If you did not request this, you can ignore this email.",
    )
    _send_via_brevo(to_email=email, subject=subject, text=text, html=html)

