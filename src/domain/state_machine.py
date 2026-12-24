"""Data-driven incident lifecycle state machine matching docs/SPEC.md Section 2."""

from __future__ import annotations

from src.domain.models import IncidentStatus


class InvalidTransitionError(ValueError):
    """Raised when an incident state transition violates the state table."""


ALLOWED_TRANSITIONS: dict[IncidentStatus, frozenset[IncidentStatus]] = {
    IncidentStatus.COLLECTING: frozenset({IncidentStatus.ANALYZING, IncidentStatus.NEEDS_HUMAN}),
    IncidentStatus.ANALYZING: frozenset({IncidentStatus.AWAITING_APPROVAL, IncidentStatus.NEEDS_HUMAN}),
    IncidentStatus.AWAITING_APPROVAL: frozenset(
        {
            IncidentStatus.EXECUTING,
            IncidentStatus.NEEDS_HUMAN,
            IncidentStatus.SELF_RECOVERED,
            IncidentStatus.COLLECTING,
        }
    ),
    IncidentStatus.EXECUTING: frozenset(
        {
            IncidentStatus.VERIFYING,
            IncidentStatus.SELF_RECOVERED,
            IncidentStatus.NEEDS_HUMAN,
        }
    ),
    IncidentStatus.VERIFYING: frozenset({IncidentStatus.RESOLVED, IncidentStatus.NEEDS_HUMAN}),
    IncidentStatus.NEEDS_HUMAN: frozenset(
        {
            IncidentStatus.COLLECTING,
            IncidentStatus.SELF_RECOVERED,
            IncidentStatus.CLOSED,
        }
    ),
    IncidentStatus.RESOLVED: frozenset(),
    IncidentStatus.SELF_RECOVERED: frozenset(),
    IncidentStatus.CLOSED: frozenset(),
}

TERMINAL_STATUSES: frozenset[IncidentStatus] = frozenset(
    {
        IncidentStatus.RESOLVED,
        IncidentStatus.SELF_RECOVERED,
        IncidentStatus.CLOSED,
    }
)


def can_transition(current: IncidentStatus, target: IncidentStatus) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, frozenset())


def assert_transition(current: IncidentStatus, target: IncidentStatus) -> None:
    if not can_transition(current, target):
        raise InvalidTransitionError(f"Transition from {current.value} to {target.value} is not allowed")
