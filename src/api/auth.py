"""Authentication endpoints (login, logout, current user)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from src.auth.deps import get_app_settings, get_current_user, get_db
from src.auth.passwords import verify_password
from src.auth.sessions import create_session, rate_limiter, revoke_session, verify_origin
from src.config import Settings
from src.db.repository import append_audit
from src.db.tables import UserRow
from src.domain.models import ActorType

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)


class UserResponse(BaseModel):
    id: str
    email: str
    full_name: str
    role: str


@router.post("/login", response_model=UserResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> UserResponse:
    verify_origin(request, settings)
    client_ip = request.client.host if request.client else "unknown"
    rate_limiter.check(f"login:{client_ip}:{payload.email.lower()}", limit=settings.login_rate_limit_per_minute)

    user = db.scalar(select(UserRow).where(UserRow.email == payload.email.strip().lower()))
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Email hoặc mật khẩu không đúng.")

    raw_token, _ = create_session(db, user.id, ttl_hours=settings.session_ttl_hours)
    append_audit(
        db,
        incident_id=None,
        actor_type=ActorType.USER,
        actor_id=user.id,
        event_type="auth.login",
        payload={"email": user.email, "role": user.role},
    )
    db.commit()

    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_hours * 3600,
        path="/",
    )
    return UserResponse(id=user.id, email=user.email, full_name=user.full_name, role=user.role)


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> dict[str, bool]:
    verify_origin(request, settings)
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        revoke_session(db, token)
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    return {"ok": True}


@router.get("/me", response_model=UserResponse)
def me(user: UserRow = Depends(get_current_user)) -> UserResponse:
    return UserResponse(id=user.id, email=user.email, full_name=user.full_name, role=user.role)
