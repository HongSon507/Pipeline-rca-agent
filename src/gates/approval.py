"""Pure approval validation gate executed before calling OrchestratorActor (Hard Rule #2)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from src.domain.hashing import compute_action_hash
from src.domain.models import (
    Action,
    ActionStatus,
    Approval,
    DecisionType,
    Incident,
    LimitsPolicy,
    UserRole,
)


@dataclass(frozen=True)
class ApprovalGateResult:
    allowed: bool
    reason: str


def validate_approval_for_execution(
    *,
    incident: Incident,
    action: Action,
    approval: Approval | None,
    approver_role: UserRole | None,
    now: datetime,
    limits: LimitsPolicy,
    actions_enabled: bool,
    executed_actions_count: int,
    unresolved_submitting_on_target: bool,
) -> ApprovalGateResult:
    if not actions_enabled:
        return ApprovalGateResult(allowed=False, reason="Cờ ACTIONS_ENABLED đang tắt.")

    if unresolved_submitting_on_target:
        return ApprovalGateResult(
            allowed=False,
            reason="Đang có hành động ở trạng thái submitting chưa đối soát xong trên cùng target_key.",
        )

    if executed_actions_count >= limits.max_actions_per_incident:
        return ApprovalGateResult(
            allowed=False,
            reason=f"Sự cố đã chạm trần {limits.max_actions_per_incident} hành động.",
        )

    if approval is None:
        return ApprovalGateResult(allowed=False, reason="Thiếu bản ghi phê duyệt của On-call.")

    if approver_role != UserRole.ON_CALL:
        return ApprovalGateResult(allowed=False, reason="Người duyệt không có vai trò On-call.")

    if approval.decision != DecisionType.APPROVE:
        return ApprovalGateResult(allowed=False, reason="Hành động đã bị từ chối.")

    if approval.action_id != action.id:
        return ApprovalGateResult(allowed=False, reason="Phê duyệt không khớp action_id.")

    if action.analysis_no != incident.analysis_no:
        return ApprovalGateResult(allowed=False, reason="Hành động thuộc lần phân tích cũ.")

    if action.status in {ActionStatus.SUCCEEDED, ActionStatus.FAILED, ActionStatus.CANCELLED, ActionStatus.SUBMITTED}:
        return ApprovalGateResult(allowed=False, reason=f"Hành động đã ở trạng thái '{action.status.value}', không dùng lại.")

    if now > approval.expires_at:
        return ApprovalGateResult(allowed=False, reason="Phê duyệt đã quá hạn 30 phút.")

    recomputed = compute_action_hash(
        action_id=action.id,
        incident_id=action.incident_id,
        analysis_no=action.analysis_no,
        action_type=action.type,
        environment=action.environment,
        pipeline=action.pipeline,
        params=action.params,
        parent_run_id=action.parent_run_id,
        code_version=action.code_version,
        policy_version=action.policy_version,
    )
    if recomputed != action.action_hash or recomputed != approval.action_hash:
        return ApprovalGateResult(allowed=False, reason="action_hash không khớp; phê duyệt mất hiệu lực.")

    return ApprovalGateResult(allowed=True, reason="ok")
