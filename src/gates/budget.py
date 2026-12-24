"""Pure LLM budget enforcement gate (Hard Rule #5)."""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.models import Incident, LimitsPolicy


@dataclass(frozen=True)
class BudgetDecision:
    allowed: bool
    reason: str
    effective_max_calls: int
    effective_max_usd: float


def check_llm_budget(
    incident: Incident,
    *,
    limits: LimitsPolicy,
    daily_cost_usd: float,
    estimated_next_call_usd: float,
) -> BudgetDecision:
    """Check call cap, incident USD cap (including bump), and daily USD cap BEFORE calling LLM."""
    bumps = min(incident.budget_bumps_used, limits.max_budget_bumps_per_incident)
    max_calls = limits.max_llm_calls_per_incident + (bumps * limits.budget_bump_calls)
    max_usd = round(limits.max_usd_per_incident + (bumps * limits.budget_bump_usd), 6)

    if incident.llm_calls >= max_calls:
        return BudgetDecision(
            allowed=False,
            reason=f"Đạt trần gọi LLM cho sự cố ({incident.llm_calls}/{max_calls}).",
            effective_max_calls=max_calls,
            effective_max_usd=max_usd,
        )

    projected_incident = round(incident.cost_usd + estimated_next_call_usd, 6)
    if projected_incident > max_usd:
        return BudgetDecision(
            allowed=False,
            reason=f"Vượt trần USD mỗi sự cố (${projected_incident:.4f} > ${max_usd:.2f}).",
            effective_max_calls=max_calls,
            effective_max_usd=max_usd,
        )

    projected_daily = round(daily_cost_usd + estimated_next_call_usd, 6)
    if projected_daily > limits.max_usd_per_day:
        return BudgetDecision(
            allowed=False,
            reason=f"Vượt trần USD mỗi ngày (${projected_daily:.4f} > ${limits.max_usd_per_day:.2f}).",
            effective_max_calls=max_calls,
            effective_max_usd=max_usd,
        )

    return BudgetDecision(
        allowed=True,
        reason="ok",
        effective_max_calls=max_calls,
        effective_max_usd=max_usd,
    )
