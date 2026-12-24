"""Idempotent script to seed default On-call and Viewer accounts (Step 7)."""

from __future__ import annotations

import logging
import os
import uuid
from datetime import UTC, datetime

from alembic.config import Config
from sqlalchemy import select

from alembic import command
from src.auth.passwords import hash_password
from src.config import get_settings
from src.db.session import get_engine_and_factory
from src.db.tables import UserRow
from src.domain.models import UserRole

logger = logging.getLogger(__name__)


def seed_default_users(database_url: str | None = None) -> list[str]:
    settings = get_settings()
    db_url = database_url or settings.database_url

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    _, factory = get_engine_and_factory(db_url)
    created: list[str] = []
    defaults = [
        (
            os.environ.get("SEED_ONCALL_EMAIL", "oncall@vsf.local"),
            os.environ.get("SEED_ONCALL_NAME", "Kỹ sư On-call"),
            os.environ.get("SEED_ONCALL_PASSWORD", "OnCall!2026"),
            UserRole.ON_CALL,
        ),
        (
            os.environ.get("SEED_VIEWER_EMAIL", "viewer@vsf.local"),
            os.environ.get("SEED_VIEWER_NAME", "Người xem (Viewer)"),
            os.environ.get("SEED_VIEWER_PASSWORD", "Viewer!2026"),
            UserRole.VIEWER,
        ),
    ]
    with factory() as session:
        for email, full_name, password, role in defaults:
            existing = session.scalar(select(UserRow).where(UserRow.email == email))
            if existing is None:
                session.add(
                    UserRow(
                        id=f"user-{uuid.uuid4().hex[:10]}",
                        email=email,
                        full_name=full_name,
                        password_hash=hash_password(password),
                        role=role.value,
                        is_active=True,
                        created_at=datetime.now(UTC),
                    )
                )
                created.append(email)
        session.commit()
    return created


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    added = seed_default_users()
    logger.info("Seeded users: %s", added or "already up-to-date")
