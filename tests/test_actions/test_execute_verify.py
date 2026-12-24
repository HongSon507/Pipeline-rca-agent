from datetime import UTC, datetime, timedelta
from pathlib import Path

from alembic.config import Config

from alembic import command
from src.db.repository import activate_action_targets
from src.db.session import build_engine, build_session_factory
from src.db.tables import ActionRow, ApprovalRow, AuditEventRow, IncidentRow, UserRow
from src.domain.hashing import compute_action_hash, compute_target_key
from src.domain.models import (
    ActionStatus,
    ActionType,
    DecisionType,
    IncidentKind,
    IncidentStatus,
    UserRole,
)
from src.domain.policy import load_policies
from src.orchestrator.dagster_actor import InMemoryFakeOrchestrator
from src.orchestrator.ports import AssetCheckInfo, AssetMaterializationInfo, RunInfo
from src.services.execute import execute_approved_action
from src.services.verify import verify_action_recovery


def _setup_db(tmp_path: Path):
    db_url = f"sqlite:///{(tmp_path / 'exec.db').as_posix()}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    engine = build_engine(db_url)
    return engine, build_session_factory(engine)


def _seed_approved_retry(session, *, action_id: str = "act-1", incident_id: str = "inc-1", parent_pipeline: str = "daily_sales_pipeline"):
    now = datetime.now(UTC)
    if session.get(UserRow, "u-oncall") is None:
        session.add(
            UserRow(
                id="u-oncall",
                email="oncall@vsf.local",
                full_name="On-call",
                password_hash="hash",
                role=UserRole.ON_CALL.value,
                is_active=True,
                created_at=now,
            )
        )
    params = {"strategy": "FROM_FAILURE", "partitions": ["2026-12-24"]}
    ah = compute_action_hash(
        action_id=action_id,
        incident_id=incident_id,
        analysis_no=1,
        action_type=ActionType.RETRY,
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        params=params,
        parent_run_id="run-parent",
        code_version="v1",
        policy_version="2026-12-25.1",
    )
    session.add(
        IncidentRow(
            id=incident_id,
            fingerprint=f"fp-{incident_id}",
            environment="sandbox",
            pipeline="daily_sales_pipeline",
            kind=IncidentKind.RUN_FAILED.value,
            status=IncidentStatus.EXECUTING.value,
            version=1,
            run_id="run-parent",
            partition="2026-12-24",
            analysis_no=1,
            opened_at=now - timedelta(minutes=10),
        )
    )
    session.flush()
    session.add(
        ActionRow(
            id=action_id,
            incident_id=incident_id,
            analysis_no=1,
            type=ActionType.RETRY.value,
            environment="sandbox",
            pipeline="daily_sales_pipeline",
            params_json=params,
            parent_run_id="run-parent",
            code_version="v1",
            policy_version="2026-12-25.1",
            action_hash=ah,
            status=ActionStatus.QUEUED.value,
            condition_matched="source_probe_ok",
            created_at=now,
            updated_at=now,
        )
    )
    session.flush()
    session.add(
        ApprovalRow(
            id=f"appr-{action_id}",
            action_id=action_id,
            action_hash=ah,
            decision=DecisionType.APPROVE.value,
            user_id="u-oncall",
            decided_at=now,
            expires_at=now + timedelta(minutes=30),
        )
    )
    session.commit()
    return ah


def test_happy_path_execute_and_verify_resolves_with_three_tags(tmp_path: Path):
    engine, factory = _setup_db(tmp_path)
    policy = load_policies("policy")
    orch = InMemoryFakeOrchestrator()
    orch.runs["run-parent"] = RunInfo(
        run_id="run-parent",
        pipeline_name="daily_sales_pipeline",
        status="FAILURE",
        partition="2026-12-24",
    )

    with factory() as session:
        _seed_approved_retry(session)
        out = execute_approved_action(
            session,
            action_id="act-1",
            reader=orch,
            actor=orch,
            policy=policy,
            actions_enabled=True,
        )
        assert out.status == "submitted"
        assert len(orch.launched_retries) == 1
        tags = orch.launched_retries[0]["tags"]
        assert isinstance(tags, dict)
        assert tags["action_id"] == "act-1"
        assert tags["incident_id"] == "inc-1"
        assert "target_key" in tags

        ver = verify_action_recovery(session, action_id="act-1", reader=orch, limits=policy.limits)
        assert ver.status == "resolved"
        inc = session.get(IncidentRow, "inc-1")
        assert inc is not None and inc.status == IncidentStatus.RESOLVED.value
        events = [e.event_type for e in session.query(AuditEventRow).all()]
        assert "action.submitting" in events
        assert "action.submitted" in events
        assert "incident.resolved" in events

    engine.dispose()


def test_crash_mid_submitting_adopts_existing_run_without_double_launch(tmp_path: Path):
    engine, factory = _setup_db(tmp_path)
    policy = load_policies("policy")
    orch = InMemoryFakeOrchestrator()
    orch.runs["run-parent"] = RunInfo(
        run_id="run-parent",
        pipeline_name="daily_sales_pipeline",
        status="FAILURE",
        partition="2026-12-24",
    )
    orch.runs["run-already-launched"] = RunInfo(
        run_id="run-already-launched",
        pipeline_name="daily_sales_pipeline",
        status="SUCCESS",
        partition="2026-12-24",
        parent_run_id="run-parent",
        tags={"action_id": "act-1", "incident_id": "inc-1"},
    )
    with factory() as session:
        _seed_approved_retry(session)
        act = session.get(ActionRow, "act-1")
        assert act is not None
        act.status = ActionStatus.SUBMITTING.value
        activate_action_targets(session, "act-1", [compute_target_key("sandbox", "daily_sales_pipeline", "2026-12-24")])
        session.commit()

        out = execute_approved_action(
            session,
            action_id="act-1",
            reader=orch,
            actor=orch,
            policy=policy,
            actions_enabled=True,
        )
        assert out.status == "adopted_existing"
        assert out.external_ref == "run-already-launched"
        assert len(orch.launched_retries) == 0
    engine.dispose()


def test_unresolved_submitting_blocks_new_action_on_same_target_even_after_reanalysis(tmp_path: Path):
    engine, factory = _setup_db(tmp_path)
    policy = load_policies("policy")
    orch = InMemoryFakeOrchestrator()
    orch.runs["run-parent"] = RunInfo(
        run_id="run-parent",
        pipeline_name="daily_sales_pipeline",
        status="FAILURE",
        partition="2026-12-24",
    )
    with factory() as session:
        _seed_approved_retry(session, action_id="act-old", incident_id="inc-old")
        old_act = session.get(ActionRow, "act-old")
        assert old_act is not None
        old_act.status = ActionStatus.SUBMITTING.value
        activate_action_targets(session, "act-old", [compute_target_key("sandbox", "daily_sales_pipeline", "2026-12-24")])
        session.commit()

        _seed_approved_retry(session, action_id="act-new", incident_id="inc-new")
        out = execute_approved_action(
            session,
            action_id="act-new",
            reader=orch,
            actor=orch,
            policy=policy,
            actions_enabled=True,
        )
        assert out.status == "blocked"
        assert len(orch.launched_retries) == 0
    engine.dispose()


def test_self_recovered_skips_launch(tmp_path: Path):
    engine, factory = _setup_db(tmp_path)
    policy = load_policies("policy")
    orch = InMemoryFakeOrchestrator()
    now = datetime.now(UTC)
    orch.runs["run-parent"] = RunInfo(
        run_id="run-parent",
        pipeline_name="daily_sales_pipeline",
        status="FAILURE",
        partition="2026-12-24",
    )
    orch.materializations[("gold_daily_revenue", "2026-12-24")] = AssetMaterializationInfo(
        asset_key="gold_daily_revenue",
        partition="2026-12-24",
        run_id="run-manual-fix",
        timestamp=now,
    )
    orch.checks[("gold_daily_revenue", "2026-12-24")] = [
        AssetCheckInfo(asset_key="gold_daily_revenue", check_name="unique_order_id", passed=True)
    ]
    with factory() as session:
        _seed_approved_retry(session)
        out = execute_approved_action(
            session,
            action_id="act-1",
            reader=orch,
            actor=orch,
            policy=policy,
            actions_enabled=True,
        )
        assert out.status == "self_recovered"
        assert len(orch.launched_retries) == 0
    engine.dispose()


def test_parent_run_from_different_pipeline_blocked(tmp_path: Path):
    engine, factory = _setup_db(tmp_path)
    policy = load_policies("policy")
    orch = InMemoryFakeOrchestrator()
    orch.runs["run-parent"] = RunInfo(
        run_id="run-parent",
        pipeline_name="unrelated_prod_pipeline",
        status="FAILURE",
        partition="2026-12-24",
    )
    with factory() as session:
        _seed_approved_retry(session)
        out = execute_approved_action(
            session,
            action_id="act-1",
            reader=orch,
            actor=orch,
            policy=policy,
            actions_enabled=True,
        )
        assert out.status == "blocked"
        assert len(orch.launched_retries) == 0
    engine.dispose()


def test_submitting_with_empty_tag_lookup_never_relaunches(tmp_path: Path):
    """C1 regression: action stuck in SUBMITTING with no tag match must escalate, NEVER call Actor."""
    engine, factory = _setup_db(tmp_path)
    policy = load_policies("policy")
    orch = InMemoryFakeOrchestrator()
    orch.runs["run-parent"] = RunInfo(
        run_id="run-parent",
        pipeline_name="daily_sales_pipeline",
        status="FAILURE",
        partition="2026-12-24",
    )
    with factory() as session:
        _seed_approved_retry(session)
        act = session.get(ActionRow, "act-1")
        assert act is not None
        act.status = ActionStatus.SUBMITTING.value
        activate_action_targets(session, "act-1", [compute_target_key("sandbox", "daily_sales_pipeline", "2026-12-24")])
        session.commit()

        out = execute_approved_action(
            session,
            action_id="act-1",
            reader=orch,
            actor=orch,
            policy=policy,
            actions_enabled=True,
        )
        assert out.status == "needs_human"
        assert len(orch.launched_retries) == 0
        inc = session.get(IncidentRow, "inc-1")
        assert inc is not None and inc.status == IncidentStatus.NEEDS_HUMAN.value
    engine.dispose()


def test_missing_parent_run_and_policy_drift_fail_closed(tmp_path: Path):
    """H5 regression: missing parent run or policy_version mismatch must block launch."""
    engine, factory = _setup_db(tmp_path)
    policy = load_policies("policy")
    orch = InMemoryFakeOrchestrator()
    with factory() as session:
        _seed_approved_retry(session)
        out = execute_approved_action(
            session,
            action_id="act-1",
            reader=orch,
            actor=orch,
            policy=policy,
            actions_enabled=True,
        )
        assert out.status == "blocked"
        assert len(orch.launched_retries) == 0
    engine.dispose()
