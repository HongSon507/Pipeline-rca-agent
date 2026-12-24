"""FastAPI authentication and RBAC dependencies."""

from __future__ import annotations

from collections.abc import Generator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from src.auth.sessions import get_user_from_token, verify_origin
from src.config import Settings, get_settings
from src.db.session import get_db_session
from src.db.tables import UserRow
from src.domain.models import UserRole


def get_app_settings() -> Settings:
    return get_settings()


def get_db(settings: Settings = Depends(get_app_settings)) -> Generator[Session, None, None]:
    yield from get_db_session(settings.database_url)


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> UserRow:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Chưa đăng nhập.")
    user = get_user_from_token(db, token)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Phiên đăng nhập hết hạn.")
    return user


def require_on_call(
    request: Request,
    user: UserRow = Depends(get_current_user),
    settings: Settings = Depends(get_app_settings),
) -> UserRow:
    verify_origin(request, settings)
    if user.role != UserRole.ON_CALL.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Chỉ kỹ sư On-call mới có quyền thực hiện thao tác này.",
        )
    return user
