from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient

from alembic import command
from src.auth.passwords import hash_password
from src.auth.sessions import rate_limiter
from src.config import Settings
from src.db.session import build_engine, build_session_factory, reset_engine_cache
from src.db.tables import ActionRow, IncidentRow, PipelineSnapshotRow, UserRow, WorkerStateRow
from src.domain.hashing import compute_action_hash
from src.domain.models import ActionStatus, ActionType, IncidentKind, IncidentStatus, UserRole
from src.main import app


@pytest.fixture
def api_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "api_test.db"
    db_url = f"sqlite:///{db_path.as_posix()}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    reset_engine_cache()
    rate_limiter.reset()
    test_settings = Settings(
        app_env="test",
        database_url=db_url,
        policy_dir="policy",
        allowed_origins="http://localhost:3000,http://testserver",
        login_rate_limit_per_minute=10,
        decision_rate_limit_per_minute=20,
    )
    monkeypatch.setattr("src.auth.deps.get_settings", lambda: test_settings)

    engine = build_engine(db_url)
    factory = build_session_factory(engine)
    now = datetime.now(UTC)

    with factory() as session:
        session.add_all(
            [
                UserRow(
                    id="u-oncall",
                    email="oncall@vsf.local",
                    full_name="On-call",
                    password_hash=hash_password("OnCall!2026"),
                    role=UserRole.ON_CALL.value,
                    is_active=True,
                    created_at=now,
                ),
                UserRow(
                    id="u-viewer",
                    email="viewer@vsf.local",
                    full_name="Viewer",
                    password_hash=hash_password("Viewer!2026"),
                    role=UserRole.VIEWER.value,
                    is_active=True,
                    created_at=now,
                ),
                WorkerStateRow(worker_id="worker-1", heartbeat_at=now, poll_cursor_json={}, status="healthy"),
                PipelineSnapshotRow(
                    environment="sandbox",
                    pipeline="daily_sales_pipeline",
                    target_asset="gold_daily_revenue",
                    last_run_id="run-1",
                    last_run_status="FAILURE",
                    last_materialized_at=now - timedelta(hours=1),
                    freshness_status="degraded",
                    open_incidents_count=1,
                    updated_at=now,
                ),
            ]
        )
        session.add(
            IncidentRow(
                id="inc-await",
                fingerprint="fp-await",
                environment="sandbox",
                pipeline="daily_sales_pipeline",
                kind=IncidentKind.RUN_FAILED.value,
                status=IncidentStatus.AWAITING_APPROVAL.value,
                version=1,
                run_id="run-1",
                partition="2026-12-24",
                analysis_no=1,
                opened_at=now - timedelta(minutes=5),
            )
        )
        session.add(
            IncidentRow(
                id="inc-human",
                fingerprint="fp-human",
                environment="sandbox",
                pipeline="daily_sales_pipeline",
                kind=IncidentKind.RUN_FAILED.value,
                status=IncidentStatus.NEEDS_HUMAN.value,
                version=1,
                partition="2026-12-23",
                analysis_no=1,
                opened_at=now - timedelta(minutes=15),
            )
        )
        session.flush()
        params = {"strategy": "FROM_FAILURE", "partitions": ["2026-12-24"]}
        ah = compute_action_hash(
            action_id="act-await",
            incident_id="inc-await",
            analysis_no=1,
            action_type=ActionType.RETRY,
            environment="sandbox",
            pipeline="daily_sales_pipeline",
            params=params,
            parent_run_id="run-1",
            code_version="v1",
            policy_version="2026-12-25.1",
        )
        session.add(
            ActionRow(
                id="act-await",
                incident_id="inc-await",
                analysis_no=1,
                type=ActionType.RETRY.value,
                environment="sandbox",
                pipeline="daily_sales_pipeline",
                params_json=params,
                parent_run_id="run-1",
                code_version="v1",
                policy_version="2026-12-25.1",
                action_hash=ah,
                status=ActionStatus.PROPOSED.value,
                condition_matched="source_probe_ok",
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()

    yield {"db_url": db_url, "action_hash": ah, "factory": factory}
    reset_engine_cache()
    engine.dispose()


def _login(client: TestClient, email: str, password: str):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def test_unauthenticated_401_and_viewer_403(api_env):
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 200
        assert client.get("/api/incidents").status_code == 401
        assert client.get("/api/pipelines").status_code == 401

        login_resp = _login(client, "viewer@vsf.local", "Viewer!2026")
        assert login_resp.status_code == 200
        set_cookie = login_resp.headers.get("set-cookie", "").lower()
        assert "httponly" in set_cookie
        assert "samesite=lax" in set_cookie

        assert client.get("/api/incidents").status_code == 200
        assert client.get("/api/pipelines").status_code == 200
        assert client.get("/api/system/status").status_code == 200

        r = client.post(
            "/api/actions/act-await/decision",
            json={"decision": "approve", "action_hash": api_env["action_hash"]},
        )
        assert r.status_code == 403
        assert client.post("/api/incidents/inc-human/reanalyze").status_code == 403
        assert client.post("/api/incidents/inc-human/close", json={"confirmed_cause": "schema_change"}).status_code == 403


def test_stale_hash_409_and_bad_origin_403(api_env):
    with TestClient(app) as client:
        assert _login(client, "oncall@vsf.local", "OnCall!2026").status_code == 200

        bad_origin = client.post(
            "/api/actions/act-await/decision",
            headers={"Origin": "https://evil.example.com"},
            json={"decision": "approve", "action_hash": api_env["action_hash"]},
        )
        assert bad_origin.status_code == 403

        stale = client.post(
            "/api/actions/act-await/decision",
            json={"decision": "approve", "action_hash": "0" * 64},
        )
        assert stale.status_code == 409


def test_concurrent_dual_approval_single_winner(api_env):
    def _attempt():
        with TestClient(app) as c:
            assert _login(c, "oncall@vsf.local", "OnCall!2026").status_code == 200
            return c.post(
                "/api/actions/act-await/decision",
                json={"decision": "approve", "action_hash": api_env["action_hash"]},
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(lambda _: _attempt(), range(2)))
    assert codes == [200, 409]


def test_reanalyze_budget_bump_and_close(api_env):
    with TestClient(app) as client:
        assert _login(client, "oncall@vsf.local", "OnCall!2026").status_code == 200

        # Budget bump allowed once
        b1 = client.post("/api/incidents/inc-human/budget-bump")
        assert b1.status_code == 200
        assert b1.json()["effective_max_calls"] == 6
        b2 = client.post("/api/incidents/inc-human/budget-bump")
        assert b2.status_code == 409

        # Close from NEEDS_HUMAN works
        closed = client.post(
            "/api/incidents/inc-human/close",
            json={"confirmed_cause": "schema_change", "note": "Updated schema contract"},
        )
        assert closed.status_code == 200
        assert closed.json()["status"] == "CLOSED"

        # Reanalyze from AWAITING_APPROVAL cancels old proposed action atomically
        re_resp = client.post("/api/incidents/inc-await/reanalyze")
        assert re_resp.status_code == 200
        assert re_resp.json()["status"] == "COLLECTING"
        assert re_resp.json()["analysis_no"] == 2
        detail = client.get("/api/incidents/inc-await").json()
        assert detail["actions"][0]["status"] == "cancelled"


def test_login_rate_limit_429(api_env):
    with TestClient(app) as client:
        codes = [
            client.post("/api/auth/login", json={"email": "nobody@vsf.local", "password": "wrong"}).status_code
            for _ in range(12)
        ]
        assert 429 in codes
