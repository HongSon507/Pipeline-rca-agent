from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic.config import Config

from alembic import command
from pipelines.daily_sales import EXPECTED_SOURCE_SCHEMA
from src.db.session import build_engine, build_session_factory
from src.db.tables import IncidentRow, SystemAlertRow, WorkerStateRow
from src.domain.models import IncidentKind
from src.domain.policy import load_policies
from src.orchestrator.dagster_actor import InMemoryFakeOrchestrator
from src.orchestrator.ports import AssetCheckInfo, AssetMaterializationInfo, RunInfo, RunLogs
from src.probes.demo import DemoSourceProbe
from src.services.collect import collect_incident_evidence
from src.services.detect import detect_once
from src.services.redact import redact_secrets, truncate_preserving_error


def _setup_db(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'detect.db').as_posix()}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    engine = build_engine(db_url)
    return engine, build_session_factory(engine)


def test_secret_redaction_strips_sensitive_tokens():
    raw = (
        "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abc123def456.sig789xyz000\n"
        "OPENAI_KEY=sk-proj1234567890abcdefghijklmnop\n"
        "url=postgresql+psycopg://app:SuperSecretPass@db.internal:5432/prod\n"
        "DB_PASSWORD=db-prefixed-secret\n"
        "AWS_SECRET_ACCESS_KEY=aws-secret-value\n"
        '{"password": "json-quoted-secret"}\n'
        "Bearer bare-bearer-token-998877\n"
        "password=my-db-pass\n"
        "aws=AKIAIOSFODNN7EXAMPLE"
    )
    cleaned = redact_secrets(raw)
    assert "SuperSecretPass" not in cleaned
    assert "sk-proj1234567890" not in cleaned
    assert "db-prefixed-secret" not in cleaned
    assert "aws-secret-value" not in cleaned
    assert "json-quoted-secret" not in cleaned
    assert "bare-bearer-token-998877" not in cleaned
    assert "my-db-pass" not in cleaned
    assert "AKIAIOSFODNN7EXAMPLE" not in cleaned
    assert "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9" not in cleaned


def test_dagster_reader_raises_on_graphql_error_typename():
    import pytest

    from src.orchestrator.dagster_reader import DagsterReader
    from src.orchestrator.graphql import DagsterGraphQLError

    reader = DagsterReader("http://127.0.0.1:9")

    class _ErrClient:
        def execute(self, _q, _v=None):
            return {"runsOrError": {"__typename": "PythonError", "message": "boom"}}

    reader._client = _ErrClient()  # type: ignore[assignment]
    with pytest.raises(DagsterGraphQLError):
        reader.find_run_by_action_tag("act-1")


def test_truncation_preserves_first_error_and_context():
    lines = [f"INFO noise line {i}" for i in range(500)]
    lines[300] = "ERROR BinderException: missing column 'amount'"
    lines[301] = "Traceback line 1: transform.sql"
    text = "\n".join(lines)
    truncated, was_truncated = truncate_preserving_error(text, max_chars=1200)
    assert was_truncated is True
    assert "ERROR BinderException: missing column 'amount'" in truncated
    assert "Traceback line 1: transform.sql" in truncated


def test_double_poll_opens_one_incident_and_disconnect_preserves_cursor(tmp_path: Path):
    engine, factory = _setup_db(tmp_path)
    expectations = load_policies("policy").expectations
    now = datetime.now(UTC)
    orch = InMemoryFakeOrchestrator()
    orch.runs["run-fail-1"] = RunInfo(
        run_id="run-fail-1",
        pipeline_name="daily_sales_pipeline",
        status="FAILURE",
        partition="2026-12-24",
        tags={"environment": "sandbox"},
        started_at=now - timedelta(minutes=2),
        ended_at=now - timedelta(minutes=1),
        error_message="ConnectionTimeoutError: timed out",
    )
    orch.logs["run-fail-1"] = RunLogs(
        run_id="run-fail-1",
        raw_text="INFO connecting with token=sk-testsecretkey1234567890\nERROR ConnectionTimeoutError: timed out",
        error_class="ConnectionTimeoutError",
        error_message="timed out",
    )
    orch.materializations[("gold_daily_revenue", None)] = AssetMaterializationInfo(
        asset_key="gold_daily_revenue", partition="2026-12-24", run_id="run-prev", timestamp=now - timedelta(minutes=10)
    )
    orch.materializations[("orders_feed", None)] = AssetMaterializationInfo(
        asset_key="orders_feed", partition="2026-12-24", run_id="run-o", timestamp=now - timedelta(minutes=10)
    )
    orch.checks[("gold_daily_revenue", None)] = [
        AssetCheckInfo(asset_key="gold_daily_revenue", check_name="unique_order_id", passed=True)
    ]

    with factory() as session:
        r1 = detect_once(session, worker_id="w1", reader=orch, expectations=expectations, now=now)
        r2 = detect_once(session, worker_id="w1", reader=orch, expectations=expectations, now=now + timedelta(seconds=15))
        assert len(r1["opened"]) == 1
        assert len(r2["opened"]) == 0
        ws_before = session.get(WorkerStateRow, "w1")
        assert ws_before is not None
        saved_cursor = dict(ws_before.poll_cursor_json)

        # Simulate Dagster outage -> ONE system alert, NO incident storm, cursor preserved
        class _BrokenReader(InMemoryFakeOrchestrator):
            def list_recent_runs(self, *, limit: int = 50, since: datetime | None = None):
                raise RuntimeError("Dagster unreachable")

        r3 = detect_once(session, worker_id="w1", reader=_BrokenReader(), expectations=expectations, now=now + timedelta(seconds=30))
        assert r3["alerted"] is True
        assert r3["cursor_preserved"] is True
        assert session.query(SystemAlertRow).filter_by(active=True).count() == 1
        ws_after = session.get(WorkerStateRow, "w1")
        assert ws_after is not None
        assert ws_after.poll_cursor_json == saved_cursor

        # Collect evidence redacts secrets
        inc = session.query(IncidentRow).first()
        assert inc is not None
        probe = DemoSourceProbe(tmp_path / "missing.duckdb", {})
        evidence, cond = collect_incident_evidence(
            session,
            inc,
            reader=orch,
            probe=probe,
            baseline_schema=EXPECTED_SOURCE_SCHEMA,
        )
        assert cond.has_log_evidence
        all_text = "\n".join(e.content for e in evidence)
        assert "sk-testsecretkey1234567890" not in all_text
        assert "[REDACTED" in all_text

    engine.dispose()


def test_detect_silent_data_late_and_check_failed_on_green_run(tmp_path: Path):
    engine, factory = _setup_db(tmp_path)
    expectations = load_policies("policy").expectations
    now = datetime.now(UTC)
    orch = InMemoryFakeOrchestrator()
    # No failed runs! Materialization is 6 hours old (> 180m SLA) and asset check FAILED.
    orch.materializations[("gold_daily_revenue", None)] = AssetMaterializationInfo(
        asset_key="gold_daily_revenue", partition="2026-12-24", run_id="run-old", timestamp=now - timedelta(hours=6)
    )
    orch.checks[("gold_daily_revenue", None)] = [
        AssetCheckInfo(asset_key="gold_daily_revenue", check_name="unique_order_id", passed=False)
    ]
    orch.materializations[("orders_feed", None)] = AssetMaterializationInfo(
        asset_key="orders_feed", partition="2026-12-24", run_id="run-ok", timestamp=now - timedelta(minutes=10)
    )

    with factory() as session:
        detect_once(session, worker_id="w1", reader=orch, expectations=expectations, now=now)
        kinds = {r.kind for r in session.query(IncidentRow).all()}
        assert IncidentKind.DATA_LATE.value in kinds
        assert IncidentKind.CHECK_FAILED.value in kinds

    engine.dispose()
