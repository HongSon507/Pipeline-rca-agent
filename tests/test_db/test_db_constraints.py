import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from alembic import command
from src.db.repository import (
    ConflictError,
    activate_action_targets,
    append_audit,
    release_action_targets,
)
from src.db.session import build_engine, build_session_factory
from src.db.tables import ActionRow, AuditEventRow, IncidentRow
from src.domain.hashing import compute_action_hash, compute_target_key
from src.domain.models import ActionStatus, ActionType, ActorType, IncidentKind, IncidentStatus


def _migrated_sqlite_url(tmp_path: Path) -> str:
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    return db_url


def test_audit_events_immutable_by_db_trigger(tmp_path: Path):
    db_url = _migrated_sqlite_url(tmp_path)
    engine = build_engine(db_url)
    factory = build_session_factory(engine)

    with factory() as session:
        append_audit(
            session,
            incident_id=None,
            actor_type=ActorType.SYSTEM,
            actor_id="test",
            event_type="system.boot",
            payload={"ok": True},
        )
        session.commit()

    with factory() as session:
        row = session.query(AuditEventRow).first()
        assert row is not None
        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(text("UPDATE audit_events SET event_type = 'tampered' WHERE seq = :s"), {"s": row.seq})
            session.flush()
        session.rollback()

    with factory() as session:
        row = session.query(AuditEventRow).first()
        assert row is not None
        with pytest.raises(DBAPIError, match="append-only"):
            session.execute(text("DELETE FROM audit_events WHERE seq = :s"), {"s": row.seq})
            session.flush()
        session.rollback()

    engine.dispose()


def test_action_targets_unique_when_active(tmp_path: Path):
    db_url = _migrated_sqlite_url(tmp_path)
    engine = build_engine(db_url)
    factory = build_session_factory(engine)
    now = datetime.now(UTC)
    target_key = compute_target_key("sandbox", "daily_sales_pipeline", "2026-12-24")

    with factory() as session:
        session.add(
            IncidentRow(
                id="inc-1",
                fingerprint="fp-1",
                environment="sandbox",
                pipeline="daily_sales_pipeline",
                kind=IncidentKind.RUN_FAILED.value,
                status=IncidentStatus.EXECUTING.value,
                version=1,
                opened_at=now,
            )
        )
        session.flush()
        for act_id in ("act-1", "act-2"):
            h = compute_action_hash(
                action_id=act_id,
                incident_id="inc-1",
                analysis_no=1,
                action_type=ActionType.RETRY,
                environment="sandbox",
                pipeline="daily_sales_pipeline",
                params={"partition": "2026-12-24"},
                parent_run_id="run-1",
                code_version="v1",
                policy_version="2026-12-25.1",
            )
            session.add(
                ActionRow(
                    id=act_id,
                    incident_id="inc-1",
                    analysis_no=1,
                    type=ActionType.RETRY.value,
                    environment="sandbox",
                    pipeline="daily_sales_pipeline",
                    params_json={"partition": "2026-12-24"},
                    parent_run_id="run-1",
                    code_version="v1",
                    policy_version="2026-12-25.1",
                    action_hash=h,
                    status=ActionStatus.SUBMITTING.value,
                    created_at=now,
                    updated_at=now,
                )
            )
        session.commit()

    with factory() as session:
        activate_action_targets(session, "act-1", [target_key])
        session.commit()

    # Second active action on SAME target_key MUST be rejected by DB unique index
    with factory() as session:
        with pytest.raises((ConflictError, IntegrityError)):
            activate_action_targets(session, "act-2", [target_key])
        session.rollback()

    # Once act-1 releases its target, act-2 may acquire it
    with factory() as session:
        release_action_targets(session, "act-1")
        activate_action_targets(session, "act-2", [target_key])
        session.commit()

    engine.dispose()


@pytest.mark.integration
def test_postgres_worker_role_cannot_write_approvals():
    worker_url = os.environ.get("TEST_WORKER_DATABASE_URL")
    if not worker_url:
        pytest.skip("TEST_WORKER_DATABASE_URL not set (run with docker compose up -d postgres)")
    engine = create_engine(worker_url)
    with engine.connect() as conn:
        with pytest.raises(DBAPIError):
            conn.execute(
                text(
                    "INSERT INTO approvals (id, action_id, action_hash, decision, user_id, decided_at, expires_at) "
                    "VALUES ('a1', 'act-1', 'hash', 'approve', 'u1', NOW(), NOW())"
                )
            )
    engine.dispose()
