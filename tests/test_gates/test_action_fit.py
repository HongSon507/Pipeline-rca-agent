from src.domain.models import ActionType, Cause, Hypothesis
from src.domain.policy import load_policies
from src.gates.action_fit import MeasuredConditions, evaluate_action_fit


def _h(cause: Cause, conf: float = 0.9, rank: int = 1) -> Hypothesis:
    return Hypothesis(
        id=f"h-{rank}",
        incident_id="inc-1",
        analysis_no=1,
        rank=rank,
        cause=cause,
        summary="summary",
        confidence=conf,
        model="fake",
        prompt_version="v1",
    )


def test_source_late_branches_on_data_availability():
    playbook = load_policies("policy").playbook
    missing = evaluate_action_fit([_h(Cause.SOURCE_LATE)], MeasuredConditions(source_data_available=False), playbook)
    assert missing.needs_human
    assert missing.proposed_action_type is None
    assert missing.forbidden_retry

    ready = evaluate_action_fit([_h(Cause.SOURCE_LATE)], MeasuredConditions(source_data_available=True), playbook)
    assert not ready.needs_human
    assert ready.proposed_action_type == ActionType.BACKFILL


def test_forbidden_causes_never_propose_retry():
    playbook = load_policies("policy").playbook
    for cause in (
        Cause.SCHEMA_CHANGE,
        Cause.DATA_QUALITY,
        Cause.CODE_BUG,
        Cause.CREDENTIAL,
        Cause.RESOURCE_LIMIT,
        Cause.UNKNOWN,
    ):
        res = evaluate_action_fit([_h(cause)], MeasuredConditions(source_probe_ok=True), playbook)
        assert res.needs_human
        assert res.proposed_action_type is None
        assert res.forbidden_retry


def test_conflicting_close_tie_forces_needs_human():
    playbook = load_policies("policy").playbook
    res = evaluate_action_fit(
        [_h(Cause.SOURCE_UNAVAILABLE, conf=0.55, rank=1), _h(Cause.SCHEMA_CHANGE, conf=0.48, rank=2)],
        MeasuredConditions(source_probe_ok=True),
        playbook,
    )
    assert res.needs_human
    assert res.condition_matched == "conflicting_tie"
    assert res.proposed_action_type is None


def test_missing_log_evidence_forces_needs_human():
    playbook = load_policies("policy").playbook
    res = evaluate_action_fit([_h(Cause.SOURCE_UNAVAILABLE)], MeasuredConditions(has_log_evidence=False, source_probe_ok=True), playbook)
    assert res.needs_human
    assert res.proposed_action_type is None
