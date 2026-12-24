from src.domain.hashing import compute_action_hash, compute_evidence_sha256, compute_target_key
from src.domain.models import ActionType


def test_action_hash_invariant_to_key_order():
    h1 = compute_action_hash(
        action_id="act-1",
        incident_id="inc-1",
        analysis_no=1,
        action_type=ActionType.BACKFILL,
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        params={"b": 2, "a": {"y": 20, "x": 10}},
        parent_run_id="run-123",
        code_version="v1",
        policy_version="2026-12-25.1",
    )
    h2 = compute_action_hash(
        action_id="act-1",
        incident_id="inc-1",
        analysis_no=1,
        action_type="backfill",
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        params={"a": {"x": 10, "y": 20}, "b": 2},
        parent_run_id="run-123",
        code_version="v1",
        policy_version="2026-12-25.1",
    )
    assert h1 == h2
    assert len(h1) == 64


def test_action_hash_changes_on_param_or_analysis_change():
    base = compute_action_hash(
        action_id="act-1",
        incident_id="inc-1",
        analysis_no=1,
        action_type=ActionType.RETRY,
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        params={"partition": "2026-12-24"},
        parent_run_id="run-123",
        code_version="v1",
        policy_version="2026-12-25.1",
    )
    changed_param = compute_action_hash(
        action_id="act-1",
        incident_id="inc-1",
        analysis_no=1,
        action_type=ActionType.RETRY,
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        params={"partition": "2026-12-23"},
        parent_run_id="run-123",
        code_version="v1",
        policy_version="2026-12-25.1",
    )
    changed_analysis = compute_action_hash(
        action_id="act-1",
        incident_id="inc-1",
        analysis_no=2,
        action_type=ActionType.RETRY,
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        params={"partition": "2026-12-24"},
        parent_run_id="run-123",
        code_version="v1",
        policy_version="2026-12-25.1",
    )
    assert base != changed_param
    assert base != changed_analysis


def test_target_key_deterministic():
    k1 = compute_target_key("sandbox", "daily_sales_pipeline", "2026-12-24")
    k2 = compute_target_key("sandbox", "daily_sales_pipeline", "2026-12-24")
    k3 = compute_target_key("sandbox", "daily_sales_pipeline", "2026-12-23")
    assert k1 == k2
    assert k1 != k3
    assert len(compute_evidence_sha256("sample log")) == 64
