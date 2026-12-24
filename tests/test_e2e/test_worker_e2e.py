from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic.config import Config
from sqlalchemy import select

from alembic import command
from src.db.repository import enqueue_job
from src.db.session import build_engine, build_session_factory
from src.db.tables import ActionRow, ApprovalRow, AuditEventRow, IncidentRow, JobRow, UserRow
from src.domain.hashing import compute_action_hash
from src.domain.models import (
    ActionStatus,
    ActionType,
    DecisionType,
    IncidentKind,
    IncidentStatus,
    JobKind,
    UserRole,
)
from src.domain.policy import load_policies
from src.orchestrator.dagster_actor import InMemoryFakeOrchestrator
from src.orchestrator.ports import RunInfo, RunLogs
from src.services.fake_llm import FakeLLMClient
from src.worker import process_next_job, recover_unfinished_incidents


def _setup(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'e2e.db').as_posix()}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    engine = build_engine(db_url)
    return engine, build_session_factory(engine)


def test_restart_recovery_reenqueues_unfinished_states(tmp_path: Path):
    engine, factory = _setup(tmp_path)
    now = datetime.now(UTC)
    with factory() as session:
        for st in (IncidentStatus.COLLECTING, IncidentStatus.ANALYZING, IncidentStatus.EXECUTING, IncidentStatus.VERIFYING):
            session.add(
                IncidentRow(
                    id=f"inc-{st.value}",
                    fingerprint=f"fp-{st.value}",
                    environment="sandbox",
                    pipeline="daily_sales_pipeline",
                    kind=IncidentKind.RUN_FAILED.value,
                    status=st.value,
                    version=1,
                    opened_at=now,
                )
            )
        session.flush()
        for st in (IncidentStatus.EXECUTING, IncidentStatus.VERIFYING):
            session.add(
                ActionRow(
                    id=f"act-{st.value}",
                    incident_id=f"inc-{st.value}",
                    analysis_no=1,
                    type=ActionType.RETRY.value,
                    environment="sandbox",
                    pipeline="daily_sales_pipeline",
                    params_json={"partitions": ["2026-12-24"]},
                    policy_version="2026-12-25.1",
                    action_hash="a" * 64,
                    status=ActionStatus.QUEUED.value if st == IncidentStatus.EXECUTING else ActionStatus.SUBMITTED.value,
                    external_ref="run-x" if st == IncidentStatus.VERIFYING else None,
                    created_at=now,
                    updated_at=now,
                )
            )
        session.commit()

        count = recover_unfinished_incidents(session)
        assert count == 4
        kinds = {j.kind for j in session.query(JobRow).all()}
        assert kinds == {JobKind.COLLECT.value, JobKind.ANALYZE.value, JobKind.EXECUTE.value, JobKind.VERIFY.value}
    engine.dispose()


def test_rejection_spawns_zero_runs_and_audit_is_recorded(tmp_path: Path):
    engine, factory = _setup(tmp_path)
    policy = load_policies("policy")
    orch = InMemoryFakeOrchestrator()
    llm = FakeLLMClient()
    now = datetime.now(UTC)
    orch.runs["run-1"] = RunInfo(
        run_id="run-1", pipeline_name="daily_sales_pipeline", status="FAILURE", partition="2026-12-24"
    )
    orch.logs["run-1"] = RunLogs(run_id="run-1", raw_text="ERROR ConnectionTimeoutError: timed out")

    with factory() as session:
        session.add(
            UserRow(
                id="u-oncall", email="oncall@vsf.local", full_name="On-call",
                password_hash="h", role=UserRole.ON_CALL.value, is_active=True, created_at=now,
            )
        )
        session.add(
            IncidentRow(
                id="inc-rej", fingerprint="fp-rej", environment="sandbox", pipeline="daily_sales_pipeline",
                kind=IncidentKind.RUN_FAILED.value, status=IncidentStatus.EXECUTING.value, version=2,
                run_id="run-1", partition="2026-12-24", analysis_no=1, opened_at=now - timedelta(minutes=2),
            )
        )
        session.flush()
        params = {"strategy": "FROM_FAILURE", "partitions": ["2026-12-24"]}
        ah = compute_action_hash(
            action_id="act-rej", incident_id="inc-rej", analysis_no=1, action_type=ActionType.RETRY,
            environment="sandbox", pipeline="daily_sales_pipeline", params=params, parent_run_id="run-1",
            code_version="v1", policy_version=policy.environments.policy_version,
        )
        session.add(
            ActionRow(
                id="act-rej", incident_id="inc-rej", analysis_no=1, type=ActionType.RETRY.value,
                environment="sandbox", pipeline="daily_sales_pipeline", params_json=params,
                parent_run_id="run-1", code_version="v1", policy_version=policy.environments.policy_version,
                action_hash=ah, status=ActionStatus.PROPOSED.value, created_at=now, updated_at=now,
            )
        )
        session.flush()
        session.add(
            ApprovalRow(
                id="appr-rej", action_id="act-rej", action_hash=ah, decision=DecisionType.REJECT.value,
                user_id="u-oncall", reason="Manual check first", decided_at=now, expires_at=now + timedelta(minutes=30),
            )
        )
        enqueue_job(session, incident_id="inc-rej", kind=JobKind.EXECUTE, payload={"action_id": "act-rej"})
        session.commit()

    process_next_job(
        factory, worker_id="w1", reader=orch, actor=orch, llm=llm, policy=policy, actions_enabled=True
    )
    assert len(orch.launched_retries) == 0
    assert len(orch.launched_backfills) == 0
    with factory() as session:
        events = [e.event_type for e in session.scalars(select(AuditEventRow)).all()]
        assert "action.blocked_approval_gate" in events
    engine.dispose()
