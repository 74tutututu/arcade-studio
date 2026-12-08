"""Authentication routes: register, login, logout, me, and OAuth stubs."""

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel, field_validator
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from app.config import Settings
from app.deps import get_session, get_settings
from app.models import Session, User

router = APIRouter(prefix="/api/auth", tags=["auth"])

_ph = PasswordHasher()
SESSION_COOKIE = "session_id"
SESSION_TTL_DAYS = 7


# ---------------------------------------------------------------------------
# Shared validators
# ---------------------------------------------------------------------------


def _normalize_email(value: str) -> str:
    value = value.strip().lower()
    if "@" not in value or len(value) > 320:
        raise ValueError("Invalid email address")
    return value


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class RegisterRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if len(value) < 6:
            raise ValueError("密码至少 6 个字符")
        return value


class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _normalize_email(value)


class UserOut(BaseModel):
    id: UUID
    email: str


# ---------------------------------------------------------------------------
# Dependency: resolve current user from cookie
# ---------------------------------------------------------------------------


def get_current_user(
    db: Annotated[DbSession, Depends(get_session)],
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> User:
    if not session_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    # Guard against malformed (non-UUID) cookie values before hitting the DB.
    try:
        UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=401, detail="Not authenticated") from None
    now = datetime.now(UTC)
    row = db.execute(
        select(Session).where(
            Session.id == session_id,
            Session.expires_at > now,
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/register", status_code=201)
def register(
    body: RegisterRequest,
    db: Annotated[DbSession, Depends(get_session)],
) -> UserOut:
    hashed = _ph.hash(body.password)
    user = User(email=body.email, hashed_password=hashed)
    db.add(user)
    try:
        db.flush()  # flush to detect IntegrityError before get_session commits
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email already registered") from None
    db.refresh(user)
    return UserOut(id=user.id, email=user.email)


@router.post("/login")
def login(
    body: LoginRequest,
    response: Response,
    db: Annotated[DbSession, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> UserOut:
    user = db.execute(select(User).where(User.email == body.email)).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="Account not found")
    try:
        _ph.verify(user.hashed_password, body.password)
    except (VerifyMismatchError, InvalidHashError):
        # InvalidHashError covers sentinel hashes (e.g. seed accounts set to "seed-no-login").
        raise HTTPException(status_code=401, detail="Incorrect password") from None

    expires = datetime.now(UTC) + timedelta(days=SESSION_TTL_DAYS)
    session = Session(user_id=user.id, expires_at=expires)
    db.add(session)
    db.flush()  # let get_session own the final commit
    db.refresh(session)

    response.set_cookie(
        key=SESSION_COOKIE,
        value=str(session.id),
        httponly=True,
        samesite="lax",
        path="/",
        max_age=SESSION_TTL_DAYS * 86400,
        secure=not settings.debug,
    )
    return UserOut(id=user.id, email=user.email)


@router.post("/logout")
def logout(
    response: Response,
    db: Annotated[DbSession, Depends(get_session)],
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> dict[str, str]:
    if session_id:
        try:
            UUID(session_id)
            db.execute(delete(Session).where(Session.id == session_id))
        except ValueError:
            pass  # malformed cookie — still clear it below
    response.delete_cookie(key=SESSION_COOKIE, path="/")
    return {"detail": "Logged out"}


@router.get("/me")
def me(current_user: Annotated[User, Depends(get_current_user)]) -> UserOut:
    return UserOut(id=current_user.id, email=current_user.email)


# ---------------------------------------------------------------------------
# OAuth stubs — real implementation steps in comments below
# ---------------------------------------------------------------------------


@router.get("/google")
def google_oauth_start() -> None:
    # To implement Google OAuth:
    # 1. Install `authlib` and add `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` to Settings.
    # 2. Build the authorization URL via authlib OAuth client targeting
    #    https://accounts.google.com/o/oauth2/v2/auth with scopes openid, email.
    # 3. Store a PKCE code_verifier in a short-lived server-side state or signed cookie.
    # 4. Redirect the user to the authorization URL.
    raise HTTPException(status_code=501, detail="Google OAuth not yet implemented")


@router.get("/google/callback")
def google_oauth_callback() -> None:
    # To implement Google OAuth callback:
    # 1. Validate the `state` parameter and exchange `code` for tokens using authlib.
    # 2. Fetch the user's profile from https://openidconnect.googleapis.com/v1/userinfo.
    # 3. Upsert a User row (email from profile, hashed_password = '' for OAuth users).
    # 4. Create a Session row and set the HttpOnly cookie as in /login.
    # 5. Redirect to the frontend home page.
    raise HTTPException(status_code=501, detail="Google OAuth not yet implemented")


@router.get("/github")
def github_oauth_start() -> None:
    # To implement GitHub OAuth:
    # 1. Install `authlib` and add `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` to Settings.
    # 2. Redirect to https://github.com/login/oauth/authorize with scope=user:email.
    # 3. Store a random `state` value in a short-lived cookie to prevent CSRF.
    raise HTTPException(status_code=501, detail="GitHub OAuth not yet implemented")


@router.get("/github/callback")
def github_oauth_callback() -> None:
    # To implement GitHub OAuth callback:
    # 1. Validate the `state` cookie, exchange `code` via POST to
    #    https://github.com/login/oauth/access_token.
    # 2. Fetch the primary email from https://api.github.com/user/emails.
    # 3. Upsert a User row and create a Session as in /login.
    # 4. Redirect to the frontend home page.
    raise HTTPException(status_code=501, detail="GitHub OAuth not yet implemented")
