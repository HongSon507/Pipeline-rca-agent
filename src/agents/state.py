"""Typed state for the 4-node LangGraph RCA workflow (no checkpointer, no Actor)."""

from __future__ import annotations

from typing import TypedDict

from src.domain.models import Evidence, Hypothesis, Incident
from src.gates.action_fit import ActionFitDecision, MeasuredConditions


class RCAGraphState(TypedDict, total=False):
    incident: Incident
    evidence: list[Evidence]
    conditions: MeasuredConditions
    hypotheses: list[Hypothesis]
    requested_more_evidence: list[str]
    extra_evidence_round: int
    daily_cost_usd: float
    budget_exhausted: bool
    budget_reason: str
    parse_error: str | None
    action_fit: ActionFitDecision | None
    final_status: str  # AWAITING_APPROVAL | NEEDS_HUMAN
    routing_reason: str
