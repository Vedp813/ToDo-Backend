from __future__ import annotations

import os
import secrets
from datetime import datetime, timedelta, timezone

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..deps import get_current_user, get_db
from ..models import Habit, HabitEntry, User, utcnow
from ..schemas import (
    AuthResponse,
    DeleteAccountResponse,
    FirebaseLoginRequest,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    UserOut,
    UserUpdateRequest,
)
from ..security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _build_auth_response(user: User) -> AuthResponse:
    return AuthResponse(
        access_token=create_access_token(user.id, user.email),
        refresh_token=create_refresh_token(user.id, user.email),
        user=UserOut.model_validate(user),
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    email = payload.email.strip().lower()
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        email=email,
        name=payload.name.strip() or "Habit Builder",
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _build_auth_response(user)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    return _build_auth_response(user)


@router.post("/refresh", response_model=AuthResponse)
def refresh_token(payload: RefreshRequest, db: Session = Depends(get_db)) -> AuthResponse:
    try:
        decoded = decode_token(payload.refresh_token, expected_type="refresh")
        user_id = decoded.get("sub")
        if not user_id:
            raise ValueError("Missing subject")
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )
    return _build_auth_response(user)


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    db: Session = Depends(get_db),
) -> ForgotPasswordResponse:
    settings = get_settings()
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))

    issued_code: str | None = None
    if user is not None:
        # 8-char cryptographic recovery code valid for 15 minutes
        raw_code = secrets.token_hex(4).upper()
        user.reset_token_hash = hash_password(raw_code)
        user.reset_token_expires_at = utcnow() + timedelta(minutes=15)
        db.commit()
        expose_in_response = (
            not settings.is_production
            or os.getenv("EXPOSE_RESET_TOKEN_WITHOUT_SMTP", "false").lower() == "true"
        )
        if expose_in_response:
            issued_code = raw_code

    return ForgotPasswordResponse(
        status="ok",
        message="If an account exists for that email, a password reset code has been issued.",
        reset_token=issued_code,
    )


@router.post("/reset-password")
def reset_password(
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
) -> dict:
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if (
        user is None
        or not user.reset_token_hash
        or not user.reset_token_expires_at
        or _as_utc(user.reset_token_expires_at) < utcnow()
        or not verify_password(payload.reset_token.strip(), user.reset_token_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset code",
        )

    user.password_hash = hash_password(payload.new_password)
    user.reset_token_hash = None
    user.reset_token_expires_at = None
    user.updated_at = utcnow()
    db.commit()
    return {"status": "ok"}


@router.delete("/account", response_model=DeleteAccountResponse)
def delete_account(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DeleteAccountResponse:
    """
    Google Play Account Deletion Policy compliance:
    Permanently hard-deletes the user's account, habits, and habit entries immediately,
    invalidating all existing access and refresh tokens for this user ID.
    """
    uid = current_user.id
    db.execute(delete(HabitEntry).where(HabitEntry.user_id == uid))
    db.execute(delete(Habit).where(Habit.user_id == uid))
    db.delete(current_user)
    db.commit()
    return DeleteAccountResponse(status="deleted")


@router.post("/firebase", response_model=AuthResponse)
def login_with_firebase(payload: FirebaseLoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    """Optional Firebase ID token exchange (requires FIREBASE_PROJECT_ID env var)."""
    settings = get_settings()
    if not settings.firebase_project_id:
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Firebase Sign-In is not enabled on this server. Set FIREBASE_PROJECT_ID to enable it.",
        )

    try:
        header = jwt.get_unverified_header(payload.id_token)
        kid = header.get("kid")
        if not kid:
            raise ValueError("Missing kid header")

        certs_resp = httpx.get(
            "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com",
            timeout=10.0,
        )
        certs_resp.raise_for_status()
        certs = certs_resp.json()
        cert_pem = certs.get(kid)
        if not cert_pem:
            raise ValueError("Unknown signing key")

        from cryptography.x509 import load_pem_x509_certificate

        cert = load_pem_x509_certificate(cert_pem.encode("utf-8"))
        decoded = jwt.decode(
            payload.id_token,
            cert.public_key(),
            algorithms=["RS256"],
            audience=settings.firebase_project_id,
            issuer=f"https://securetoken.google.com/{settings.firebase_project_id}",
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid Firebase ID token: {exc}",
        ) from exc

    fb_uid = decoded.get("user_id") or decoded.get("sub")
    email = (decoded.get("email") or f"{fb_uid}@firebase.local").strip().lower()
    name = (decoded.get("name") or email.split("@")[0]).strip()

    user = db.scalar(select(User).where(User.firebase_uid == fb_uid))
    if user is None:
        user = db.scalar(select(User).where(User.email == email))
        if user is not None:
            user.firebase_uid = fb_uid
        else:
            user = User(email=email, name=name, firebase_uid=fb_uid)
            db.add(user)
        db.commit()
        db.refresh(user)

    return _build_auth_response(user)


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(current_user)


@router.patch("/me", response_model=UserOut)
def update_me(
    payload: UserUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserOut:
    if payload.name is not None:
        current_user.name = payload.name.strip()
    if payload.theme_mode is not None:
        current_user.theme_mode = payload.theme_mode
    if payload.week_start_day is not None:
        current_user.week_start_day = payload.week_start_day
    db.commit()
    db.refresh(current_user)
    return UserOut.model_validate(current_user)
