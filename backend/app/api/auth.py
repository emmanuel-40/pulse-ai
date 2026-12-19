from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    MessageOut,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    UserOut,
    VerifyEmailRequest,
)
from app.services.auth import (
    clear_auth_cookie,
    create_access_token,
    get_current_user,
    hash_password,
    set_auth_cookie,
    verify_password,
)
from app.services.cache import Cache, get_cache
from app.services.email_codes import (
    can_resend,
    expiry_time,
    generate_code,
    hash_code,
    is_expired,
    send_password_reset_code,
    send_verification_code,
    verify_code,
)
from app.services.rate_limit import enforce_auth_rate_limit

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _user_out(user: User) -> UserOut:
    return UserOut(
        id=str(user.id),
        email=user.email,
        created_at=user.created_at.isoformat(),
        is_email_verified=bool(user.is_email_verified),
    )


def _normalize_email(email: str) -> str:
    return email.lower().strip()


@router.post("/register", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
) -> MessageOut:
    email = _normalize_email(str(payload.email))
    enforce_auth_rate_limit(request, cache, "register", email=email)
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        if existing.is_email_verified:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
        # Unverified existing account: refresh code and allow completing verification.
        if not can_resend(existing.email_verify_sent_at):
            raise HTTPException(status_code=429, detail="Please wait before requesting another code.")
        code = generate_code()
        existing.password_hash = hash_password(payload.password)
        existing.email_verify_code_hash = hash_code(code)
        existing.email_verify_expires_at = expiry_time()
        existing.email_verify_sent_at = datetime.now(timezone.utc)
        db.commit()
        try:
            send_verification_code(email, code)
        except RuntimeError:
            # Keep code saved; user can resend.
            return MessageOut(message="Verification code created. If email delivery is delayed, use resend.")
        return MessageOut(message="Verification code sent. Check your email to verify your account.")

    code = generate_code()
    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        is_email_verified=False,
        email_verify_code_hash=hash_code(code),
        email_verify_expires_at=expiry_time(),
        email_verify_sent_at=datetime.now(timezone.utc),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered") from None

    try:
        send_verification_code(email, code)
    except RuntimeError:
        # User exists with code; they can use resend.
        return MessageOut(message="Verification code created. If email delivery is delayed, use resend.")
    return MessageOut(message="Verification code sent. Check your email to verify your account.")


@router.post("/verify-email", response_model=UserOut)
def verify_email(
    payload: VerifyEmailRequest,
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
) -> UserOut:
    email = _normalize_email(str(payload.email))
    enforce_auth_rate_limit(request, cache, "verify-email", email=email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired code")

    if user.is_email_verified:
        token = create_access_token(user.id)
        set_auth_cookie(response, token)
        return _user_out(user)

    if is_expired(user.email_verify_expires_at) or not verify_code(payload.code, user.email_verify_code_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired code")

    user.is_email_verified = True
    user.email_verify_code_hash = None
    user.email_verify_expires_at = None
    user.email_verify_sent_at = None
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id)
    set_auth_cookie(response, token)
    return _user_out(user)


@router.post("/resend-verification", response_model=MessageOut)
def resend_verification(
    payload: ResendVerificationRequest,
    request: Request,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
) -> MessageOut:
    email = _normalize_email(str(payload.email))
    enforce_auth_rate_limit(request, cache, "resend-verification", email=email)
    user = db.scalar(select(User).where(User.email == email))
    # Always return generic message to avoid account enumeration.
    if user is None or user.is_email_verified:
        return MessageOut(message="If the account exists, a verification code has been sent.")
    if not can_resend(user.email_verify_sent_at):
        raise HTTPException(status_code=429, detail="Please wait before requesting another code.")

    code = generate_code()
    user.email_verify_code_hash = hash_code(code)
    user.email_verify_expires_at = expiry_time()
    user.email_verify_sent_at = datetime.now(timezone.utc)
    db.commit()
    try:
        send_verification_code(email, code)
    except RuntimeError:
        return MessageOut(message="If the account exists, a verification code has been sent.")
    return MessageOut(message="If the account exists, a verification code has been sent.")


@router.post("/login", response_model=UserOut)
def login(
    payload: LoginRequest,
    response: Response,
    request: Request,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
) -> UserOut:
    email = _normalize_email(str(payload.email))
    enforce_auth_rate_limit(request, cache, "login", email=email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if not user.is_email_verified:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Please verify your email before signing in.")

    token = create_access_token(user.id)
    set_auth_cookie(response, token)
    return _user_out(user)


@router.post("/forgot-password", response_model=MessageOut)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
) -> MessageOut:
    email = _normalize_email(str(payload.email))
    enforce_auth_rate_limit(request, cache, "forgot-password", email=email)
    user = db.scalar(select(User).where(User.email == email))
    # Generic response to avoid account enumeration.
    if user is None:
        return MessageOut(message="If the account exists, a password reset code has been sent.")
    if not can_resend(user.password_reset_sent_at):
        # Still generic to avoid leaking timing details; but keep it simple.
        return MessageOut(message="If the account exists, a password reset code has been sent.")

    code = generate_code()
    user.password_reset_code_hash = hash_code(code)
    user.password_reset_expires_at = expiry_time()
    user.password_reset_sent_at = datetime.now(timezone.utc)
    db.commit()
    try:
        send_password_reset_code(email, code)
    except RuntimeError:
        return MessageOut(message="If the account exists, a password reset code has been sent.")
    return MessageOut(message="If the account exists, a password reset code has been sent.")


@router.post("/reset-password", response_model=MessageOut)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
    cache: Cache = Depends(get_cache),
) -> MessageOut:
    email = _normalize_email(str(payload.email))
    enforce_auth_rate_limit(request, cache, "reset-password", email=email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or is_expired(user.password_reset_expires_at) or not verify_code(payload.code, user.password_reset_code_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired code")

    user.password_hash = hash_password(payload.new_password)
    user.password_reset_code_hash = None
    user.password_reset_expires_at = None
    user.password_reset_sent_at = None
    # If they proved mailbox ownership via reset code, mark verified too.
    user.is_email_verified = True
    db.commit()
    return MessageOut(message="Password reset successful. You can now sign in.")


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    clear_auth_cookie(response)
    response.status_code = status.HTTP_204_NO_CONTENT


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)) -> UserOut:
    return _user_out(current_user)
