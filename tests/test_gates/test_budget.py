from datetime import UTC, datetime

from src.domain.models import Incident, IncidentKind, IncidentStatus
from src.domain.policy import load_policies
from src.gates.budget import check_llm_budget


def _inc(calls: int = 0, cost: float = 0.0, bumps: int = 0) -> Incident:
    return Incident(
        id="inc-1",
        fingerprint="fp-1",
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        kind=IncidentKind.RUN_FAILED,
        status=IncidentStatus.ANALYZING,
        version=1,
        llm_calls=calls,
        cost_usd=cost,
        budget_bumps_used=bumps,
        opened_at=datetime.now(UTC),
    )


def test_budget_allows_under_cap_and_blocks_at_call_cap():
    limits = load_policies("policy").limits
    assert check_llm_budget(_inc(calls=3, cost=0.05), limits=limits, daily_cost_usd=0.5, estimated_next_call_usd=0.01).allowed
    blocked = check_llm_budget(_inc(calls=4, cost=0.05), limits=limits, daily_cost_usd=0.5, estimated_next_call_usd=0.01)
    assert not blocked.allowed


def test_budget_blocks_incident_and_daily_usd_caps():
    limits = load_policies("policy").limits
    inc_blocked = check_llm_budget(_inc(calls=1, cost=0.24), limits=limits, daily_cost_usd=0.5, estimated_next_call_usd=0.02)
    assert not inc_blocked.allowed
    day_blocked = check_llm_budget(_inc(calls=1, cost=0.01), limits=limits, daily_cost_usd=4.99, estimated_next_call_usd=0.02)
    assert not day_blocked.allowed


def test_single_budget_bump_extends_incident_cap():
    limits = load_policies("policy").limits
    bumped = check_llm_budget(_inc(calls=4, cost=0.24, bumps=1), limits=limits, daily_cost_usd=1.0, estimated_next_call_usd=0.05)
    assert bumped.allowed
    assert bumped.effective_max_calls == 6
    assert bumped.effective_max_usd == 0.50
