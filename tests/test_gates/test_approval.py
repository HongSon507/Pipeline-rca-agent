from datetime import UTC, datetime, timedelta

from src.domain.hashing import compute_action_hash
from src.domain.models import (
    Action,
    ActionStatus,
    ActionType,
    Approval,
    DecisionType,
    Incident,
    IncidentKind,
    IncidentStatus,
    UserRole,
)
from src.domain.policy import load_policies
from src.gates.approval import validate_approval_for_execution


def _make_fixtures():
    now = datetime.now(UTC)
    inc = Incident(
        id="inc-1",
        fingerprint="fp-1",
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        kind=IncidentKind.RUN_FAILED,
        status=IncidentStatus.EXECUTING,
        version=2,
        analysis_no=1,
        opened_at=now - timedelta(minutes=5),
    )
    params = {"strategy": "FROM_FAILURE", "partitions": ["2026-12-24"]}
    ah = compute_action_hash(
        action_id="act-1",
        incident_id="inc-1",
        analysis_no=1,
        action_type=ActionType.RETRY,
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        params=params,
        parent_run_id="run-1",
        code_version="v1",
        policy_version="2026-12-25.1",
    )
    act = Action(
        id="act-1",
        incident_id="inc-1",
        analysis_no=1,
        type=ActionType.RETRY,
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        params=params,
        parent_run_id="run-1",
        code_version="v1",
        policy_version="2026-12-25.1",
        action_hash=ah,
        status=ActionStatus.QUEUED,
    )
    appr = Approval(
        id="appr-1",
        action_id="act-1",
        action_hash=ah,
        decision=DecisionType.APPROVE,
        user_id="u-oncall",
        decided_at=now,
        expires_at=now + timedelta(minutes=30),
    )
    return now, inc, act, appr


def test_valid_approval_passes():
    limits = load_policies("policy").limits
    now, inc, act, appr = _make_fixtures()
    res = validate_approval_for_execution(
        incident=inc,
        action=act,
        approval=appr,
        approver_role=UserRole.ON_CALL,
        now=now,
        limits=limits,
        actions_enabled=True,
        executed_actions_count=0,
        unresolved_submitting_on_target=False,
    )
    assert res.allowed


def test_tampered_params_expired_viewer_reuse_and_flag_blocked():
    limits = load_policies("policy").limits
    now, inc, act, appr = _make_fixtures()

    tampered = act.model_copy(update={"params": {"strategy": "ALL_STEPS", "partitions": ["2026-12-24"]}})
    assert not validate_approval_for_execution(
        incident=inc, action=tampered, approval=appr, approver_role=UserRole.ON_CALL,
        now=now, limits=limits, actions_enabled=True, executed_actions_count=0, unresolved_submitting_on_target=False,
    ).allowed

    expired = appr.model_copy(update={"expires_at": now - timedelta(seconds=1)})
    assert not validate_approval_for_execution(
        incident=inc, action=act, approval=expired, approver_role=UserRole.ON_CALL,
        now=now, limits=limits, actions_enabled=True, executed_actions_count=0, unresolved_submitting_on_target=False,
    ).allowed

    assert not validate_approval_for_execution(
        incident=inc, action=act, approval=appr, approver_role=UserRole.VIEWER,
        now=now, limits=limits, actions_enabled=True, executed_actions_count=0, unresolved_submitting_on_target=False,
    ).allowed

    assert not validate_approval_for_execution(
        incident=inc, action=act, approval=appr, approver_role=UserRole.ON_CALL,
        now=now, limits=limits, actions_enabled=False, executed_actions_count=0, unresolved_submitting_on_target=False,
    ).allowed

    assert not validate_approval_for_execution(
        incident=inc, action=act, approval=appr, approver_role=UserRole.ON_CALL,
        now=now, limits=limits, actions_enabled=True, executed_actions_count=2, unresolved_submitting_on_target=False,
    ).allowed

    assert not validate_approval_for_execution(
        incident=inc, action=act, approval=appr, approver_role=UserRole.ON_CALL,
        now=now, limits=limits, actions_enabled=True, executed_actions_count=0, unresolved_submitting_on_target=True,
    ).allowed
