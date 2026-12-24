import pytest

from src.domain.models import IncidentStatus
from src.domain.state_machine import InvalidTransitionError, assert_transition, can_transition


def test_valid_transitions_match_spec():
    assert can_transition(IncidentStatus.COLLECTING, IncidentStatus.ANALYZING)
    assert can_transition(IncidentStatus.ANALYZING, IncidentStatus.AWAITING_APPROVAL)
    assert can_transition(IncidentStatus.AWAITING_APPROVAL, IncidentStatus.COLLECTING)
    assert can_transition(IncidentStatus.AWAITING_APPROVAL, IncidentStatus.EXECUTING)
    assert can_transition(IncidentStatus.EXECUTING, IncidentStatus.VERIFYING)
    assert can_transition(IncidentStatus.VERIFYING, IncidentStatus.RESOLVED)
    assert can_transition(IncidentStatus.NEEDS_HUMAN, IncidentStatus.CLOSED)
    assert can_transition(IncidentStatus.NEEDS_HUMAN, IncidentStatus.COLLECTING)


@pytest.mark.parametrize(
    ("src", "dst"),
    [
        (IncidentStatus.COLLECTING, IncidentStatus.EXECUTING),
        (IncidentStatus.ANALYZING, IncidentStatus.EXECUTING),
        (IncidentStatus.RESOLVED, IncidentStatus.COLLECTING),
        (IncidentStatus.CLOSED, IncidentStatus.ANALYZING),
        (IncidentStatus.SELF_RECOVERED, IncidentStatus.EXECUTING),
        (IncidentStatus.COLLECTING, IncidentStatus.RESOLVED),
    ],
)
def test_invalid_transitions_rejected(src: IncidentStatus, dst: IncidentStatus):
    assert not can_transition(src, dst)
    with pytest.raises(InvalidTransitionError):
        assert_transition(src, dst)
