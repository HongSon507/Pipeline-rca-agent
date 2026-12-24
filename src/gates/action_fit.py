"""Pure conditional playbook gate mapping (cause, deterministic_condition) -> action proposal."""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.models import ActionType, Cause, Hypothesis, PlaybookPolicy, PlaybookRule


@dataclass(frozen=True)
class MeasuredConditions:
    """Deterministic facts measured by code (SourceProbe / OrchestratorReader / DB)."""

    has_log_evidence: bool = True
    source_data_available: bool = False
    source_probe_ok: bool = False
    conflicting_run_finished: bool = False
    parent_incident_resolved: bool = False
    parent_incident_open: bool = False
    # H11 deterministic vetoes: block retry/backfill regardless of LLM output
    schema_diff_present: bool = False
    credential_error_present: bool = False
    oom_present: bool = False
    check_failed_present: bool = False


@dataclass(frozen=True)
class ActionFitDecision:
    proposed_action_type: ActionType | None
    strategy: str | None
    condition_matched: str
    forbidden_retry: bool
    guidance_vi: str
    reason: str
    needs_human: bool


def _resolve_rule(cause: Cause, cond: MeasuredConditions, playbook: PlaybookPolicy) -> PlaybookRule:
    by_key = {(r.cause, r.condition): r for r in playbook.rules}

    if cause == Cause.SOURCE_LATE:
        key = (cause, "source_data_available" if cond.source_data_available else "source_data_missing")
        if key in by_key:
            return by_key[key]
    elif cause == Cause.SOURCE_UNAVAILABLE:
        key = (cause, "source_probe_ok" if cond.source_probe_ok else "source_probe_failed")
        if key in by_key:
            return by_key[key]
    elif cause == Cause.RESOURCE_CONTENTION:
        key = (cause, "conflicting_run_finished" if cond.conflicting_run_finished else "conflicting_run_active")
        if key in by_key:
            return by_key[key]
    elif cause == Cause.UPSTREAM_FAILURE:
        key = (cause, "parent_incident_resolved" if cond.parent_incident_resolved else "parent_incident_open")
        if key in by_key:
            return by_key[key]

    return by_key.get((cause, "any")) or by_key[(Cause.UNKNOWN, "any")]


def evaluate_action_fit(
    hypotheses: tuple[Hypothesis, ...] | list[Hypothesis],
    conditions: MeasuredConditions,
    playbook: PlaybookPolicy,
    *,
    tie_gap_threshold: float = 0.15,
) -> ActionFitDecision:
    """Deterministically select action type or force NEEDS_HUMAN."""
    if not conditions.has_log_evidence:
        unknown_rule = _resolve_rule(Cause.UNKNOWN, conditions, playbook)
        return ActionFitDecision(
            proposed_action_type=None,
            strategy=None,
            condition_matched="missing_log_evidence",
            forbidden_retry=True,
            guidance_vi=unknown_rule.guidance_vi,
            reason="Thiếu bằng chứng log; bắt buộc chuyển kỹ sư On-call.",
            needs_human=True,
        )

    if not hypotheses:
        unknown_rule = _resolve_rule(Cause.UNKNOWN, conditions, playbook)
        return ActionFitDecision(
            proposed_action_type=None,
            strategy=None,
            condition_matched="no_valid_hypotheses",
            forbidden_retry=True,
            guidance_vi=unknown_rule.guidance_vi,
            reason="Không có giả thuyết hợp lệ kèm trích dẫn.",
            needs_human=True,
        )

    ordered = sorted(hypotheses, key=lambda h: (-h.confidence, h.rank))
    top = ordered[0]
    top_rule = _resolve_rule(top.cause, conditions, playbook)

    if top.cause == Cause.UNKNOWN:
        return ActionFitDecision(
            proposed_action_type=None,
            strategy=None,
            condition_matched="unknown_cause",
            forbidden_retry=True,
            guidance_vi=top_rule.guidance_vi,
            reason="Nguyên nhân được phân loại là unknown.",
            needs_human=True,
        )

    # Check near-tie between top 2 hypotheses implying conflicting actions
    if len(ordered) >= 2:
        second = ordered[1]
        if (top.confidence - second.confidence) < tie_gap_threshold:
            second_rule = _resolve_rule(second.cause, conditions, playbook)
            if second_rule.action_type != top_rule.action_type:
                return ActionFitDecision(
                    proposed_action_type=None,
                    strategy=None,
                    condition_matched="conflicting_tie",
                    forbidden_retry=True,
                    guidance_vi="Hai giả thuyết sát điểm dẫn tới hành động xung đột. Chuyển kỹ sư On-call xem xét.",
                    reason=(
                        f"Xung đột giả thuyết sát điểm: {top.cause.value} ({top.confidence:.2f}) "
                        f"vs {second.cause.value} ({second.confidence:.2f})."
                    ),
                    needs_human=True,
                )

    # Deterministic safety vetoes (H11): even if prompt injection fools the LLM into
    # reporting source_unavailable while the probe is healthy, NEVER allow retry/backfill.
    veto_reason: str | None = None
    if conditions.schema_diff_present:
        veto_reason = "Phát hiện schema diff thực tế; cấm đề xuất retry bất kể kết quả LLM."
    elif conditions.credential_error_present:
        veto_reason = "Phát hiện lỗi HTTP 401/403 thực tế; cấm đề xuất retry."
    elif conditions.oom_present:
        veto_reason = "Phát hiện tín hiệu OOM/MemoryError thực tế; cấm đề xuất retry nguyên trạng."
    elif conditions.check_failed_present:
        veto_reason = "Asset check đang lỗi chất lượng dữ liệu; cấm đề xuất retry."

    if veto_reason is not None and top_rule.action_type is not None:
        return ActionFitDecision(
            proposed_action_type=None,
            strategy=None,
            condition_matched="deterministic_veto",
            forbidden_retry=True,
            guidance_vi=veto_reason,
            reason=veto_reason,
            needs_human=True,
        )

    if top_rule.action_type is None or top_rule.forbidden_retry:
        return ActionFitDecision(
            proposed_action_type=None,
            strategy=None,
            condition_matched=top_rule.condition,
            forbidden_retry=True,
            guidance_vi=top_rule.guidance_vi,
            reason=f"Playbook không cho phép tự động hành động với ({top.cause.value}, {top_rule.condition}).",
            needs_human=True,
        )

    return ActionFitDecision(
        proposed_action_type=top_rule.action_type,
        strategy=top_rule.strategy,
        condition_matched=top_rule.condition,
        forbidden_retry=False,
        guidance_vi=top_rule.guidance_vi,
        reason=f"Khớp playbook ({top.cause.value}, {top_rule.condition}).",
        needs_human=False,
    )
