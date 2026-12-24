"""DB-backed sessions, CSRF Origin check, and sliding-window rate limiting."""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
import uuid
from collections import deque
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, Request, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from src.config import Settings
from src.db.tables import SessionRow, UserRow


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_session(session: Session, user_id: str, *, ttl_hours: int) -> tuple[str, SessionRow]:
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    row = SessionRow(
        id=f"sess-{uuid.uuid4().hex[:12]}",
        user_id=user_id,
        token_hash=hash_session_token(raw_token),
        expires_at=now + timedelta(hours=ttl_hours),
        created_at=now,
    )
    session.add(row)
    session.commit()
    return raw_token, row


def get_user_from_token(session: Session, raw_token: str) -> UserRow | None:
    token_hash = hash_session_token(raw_token)
    sess = session.scalar(select(SessionRow).where(SessionRow.token_hash == token_hash))
    if sess is None:
        return None
    expires = sess.expires_at if sess.expires_at.tzinfo is not None else sess.expires_at.replace(tzinfo=UTC)
    if expires < datetime.now(UTC):
        session.execute(delete(SessionRow).where(SessionRow.id == sess.id))
        session.commit()
        return None
    user = session.get(UserRow, sess.user_id)
    if user is None or not user.is_active:
        return None
    return user


def revoke_session(session: Session, raw_token: str) -> None:
    token_hash = hash_session_token(raw_token)
    session.execute(delete(SessionRow).where(SessionRow.token_hash == token_hash))
    session.commit()


def verify_origin(request: Request, settings: Settings) -> None:
    """Protect mutating cookie-authenticated requests against CSRF."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    if not origin:
        # Allow non-browser test/CLI requests that do not send Origin only if Referer is absent too
        referer = request.headers.get("referer")
        if not referer:
            return
        from urllib.parse import urlsplit

        parsed = urlsplit(referer)
        origin = f"{parsed.scheme}://{parsed.netloc}"

    allowed = {o.strip().rstrip("/") for o in settings.allowed_origins.split(",") if o.strip()}
    if origin.rstrip("/") not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Origin '{origin}' không nằm trong danh sách cho phép.",
        )


class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str, *, limit: int, window_seconds: float = 60.0) -> None:
        now = time.monotonic()
        with self._lock:
            dq = self._buckets.setdefault(key, deque())
            while dq and (now - dq[0]) > window_seconds:
                dq.popleft()
            if len(dq) >= limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Quá nhiều yêu cầu. Vui lòng thử lại sau.",
                )
            dq.append(now)

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()
