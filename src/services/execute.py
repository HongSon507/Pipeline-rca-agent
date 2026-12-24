"""Guarded execution service enforcing ALL safety gates before calling OrchestratorActor."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.repository import (
    ConflictError,
    activate_action_targets,
    append_audit,
    count_active_actions_for_incident,
    enqueue_job,
    has_unresolved_submitting_on_target,
    release_action_targets,
    to_action,
    to_approval,
    to_incident,
    transition_incident,
)
from src.db.tables import ActionRow, ApprovalRow, IncidentRow, UserRow
from src.domain.hashing import compute_target_key
from src.domain.models import (
    ActionStatus,
    ActionType,
    ActorType,
    Cause,
    IncidentStatus,
    JobKind,
    PolicyBundle,
    UserRole,
)
from src.gates.allowlist import check_allowlist
from src.gates.approval import validate_approval_for_execution
from src.orchestrator.ports import OrchestratorActor, OrchestratorReader
from src.probes.ports import SourceProbe

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExecutionOutcome:
    status: str  # submitted | adopted_existing | self_recovered | blocked | needs_human
    external_ref: str | None = None
    reason: str = ""


def _resolve_partitions(action: ActionRow, incident: IncidentRow) -> list[str]:
    raw_parts = (action.params_json or {}).get("partitions")
    if isinstance(raw_parts, list) and raw_parts:
        return [str(p) for p in raw_parts]
    if incident.partition:
        return [incident.partition]
    return []


def _recheck_playbook_condition(
    session: Session,
    incident_row: IncidentRow,
    action_row: ActionRow,
    *,
    reader: OrchestratorReader,
    probe: SourceProbe | None,
    partitions: list[str],
) -> tuple[bool, str]:
    cond = action_row.condition_matched or ""
    if cond == "source_data_available" and probe is not None and partitions:
        all_ready = all(
            probe.has_partition_data(action_row.environment, action_row.pipeline, part) for part in partitions
        )
        if not all_ready:
            return False, "Điều kiện nguồn đã đổi: dữ liệu partition chưa sẵn sàng."
    elif cond == "source_probe_ok" and probe is not None:
        res = probe.check_connectivity(action_row.environment, action_row.pipeline)
        if not res.ok:
            return False, f"Thăm dò nguồn ngay trước khi gửi thất bại: {res.detail}"
    elif cond == "conflicting_run_finished":
        active = reader.find_active_runs_for_target(
            pipeline=action_row.pipeline,
            partition=partitions[0] if partitions else None,
        )
        if active:
            return False, f"Vẫn còn {len(active)} run tranh chấp đang chạy trên đích."
    elif cond == "parent_incident_resolved" and incident_row.parent_incident_id:
        parent = session.get(IncidentRow, incident_row.parent_incident_id)
        if parent is None or parent.status != IncidentStatus.RESOLVED.value:
            return False, "Sự cố thượng nguồn chưa RESOLVED."
    return True, "ok"


def execute_approved_action(
    session: Session,
    *,
    action_id: str,
    reader: OrchestratorReader,
    actor: OrchestratorActor,
    policy: PolicyBundle,
    actions_enabled: bool,
    probe: SourceProbe | None = None,
    now: datetime | None = None,
) -> ExecutionOutcome:
    """Execute one approved action through every deterministic gate (Hard Rules #2, #3, #8, #9)."""
    ref_time = now or datetime.now(UTC)
    action_row = session.get(ActionRow, action_id)
    if action_row is None:
        return ExecutionOutcome(status="blocked", reason=f"Action {action_id} not found")
    incident_row = session.get(IncidentRow, action_row.incident_id)
    if incident_row is None:
        return ExecutionOutcome(status="blocked", reason="Incident not found")

    approval_row = session.scalar(select(ApprovalRow).where(ApprovalRow.action_id == action_id))
    approver_role: UserRole | None = None
    if approval_row is not None:
        # C6: Select ONLY role and is_active so vsf_worker never reads password_hash on Postgres!
        user_row = session.execute(
            select(UserRow.role, UserRow.is_active).where(UserRow.id == approval_row.user_id)
        ).first()
        if user_row is not None and user_row.is_active:
            approver_role = UserRole(user_row.role)

    incident = to_incident(incident_row)
    action = to_action(action_row)
    approval = to_approval(approval_row) if approval_row else None
    partitions = _resolve_partitions(action_row, incident_row)
    target_keys = (
        [compute_target_key(action.environment, action.pipeline, p) for p in partitions]
        if partitions
        else [compute_target_key(action.environment, action.pipeline, None)]
    )

    # C1: Require incident status EXECUTING before launching or adopting an action
    if IncidentStatus(incident_row.status) != IncidentStatus.EXECUTING:
        reason = f"Incident is in status '{incident_row.status}', expected EXECUTING."
        append_audit(
            session,
            incident_id=incident.id,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="action.blocked_wrong_state",
            payload={"action_id": action.id, "status": incident_row.status, "reason": reason},
        )
        session.commit()
        return ExecutionOutcome(status="blocked", reason=reason)

    # C1: For actions already in SUBMITTING (e.g. crash mid-flight), ONLY reconcile via tag lookup;
    # NEVER call OrchestratorActor again!
    if action.status == ActionStatus.SUBMITTING:
        try:
            existing_run = reader.find_run_by_action_tag(action.id)
            existing_bf = reader.find_backfill_by_action_tag(action.id) if action.type == ActionType.BACKFILL else None
        except Exception as exc:
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.needs_human",
                payload={"action_id": action.id, "reason": f"Submitting reconciliation lookup failed: {exc}"},
            )
            session.commit()
            return ExecutionOutcome(status="needs_human", reason=f"Tag lookup failed during reconciliation: {exc}")

        existing_ref = (
            existing_run.run_id
            if existing_run is not None
            else (existing_bf.backfill_id if existing_bf is not None else None)
        )
        if existing_ref is not None:
            action_row.status = ActionStatus.SUBMITTED.value
            action_row.external_ref = existing_ref
            action_row.updated_at = ref_time
            append_audit(
                session,
                incident_id=incident.id,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="action.adopted_existing",
                payload={"action_id": action.id, "external_ref": existing_ref},
            )
            transition_incident(
                session,
                incident_row,
                IncidentStatus.VERIFYING,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.verifying",
                payload={"action_id": action.id, "external_ref": existing_ref, "adopted": True},
            )
            enqueue_job(session, incident_id=incident.id, kind=JobKind.VERIFY, payload={"action_id": action.id})
            session.commit()
            return ExecutionOutcome(status="adopted_existing", external_ref=existing_ref, reason="Adopted existing run/backfill via tag.")

        # Nothing found yet — first request may still be in flight. Stay locked and escalate!
        transition_incident(
            session,
            incident_row,
            IncidentStatus.NEEDS_HUMAN,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="action.reconcile_unresolved",
            payload={"action_id": action.id, "reason": "Action stuck in submitting with no matching tag; refusing blind resubmit."},
        )
        session.commit()
        return ExecutionOutcome(status="needs_human", reason="Action stuck in submitting; refusing blind resubmit (Hard Rule #8).")

    unresolved_submitting = any(has_unresolved_submitting_on_target(session, tk) for tk in target_keys)

    # H5: Verify action.policy_version matches CURRENT loaded policy
    if action.policy_version != policy.environments.policy_version:
        reason = (
            f"policy_version đã thay đổi ({action.policy_version} != {policy.environments.policy_version}); "
            "cần phân tích và duyệt lại."
        )
        append_audit(
            session,
            incident_id=incident.id,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="action.blocked_policy_drift",
            payload={"action_id": action.id, "reason": reason},
        )
        transition_incident(
            session,
            incident_row,
            IncidentStatus.NEEDS_HUMAN,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="incident.needs_human",
            payload={"reason": reason},
        )
        session.commit()
        return ExecutionOutcome(status="blocked", reason=reason)

    executed_count = count_active_actions_for_incident(session, incident.id)
    # Count only actions other than this one if already queued
    if action.status in {ActionStatus.QUEUED, ActionStatus.SUBMITTING}:
        executed_count = max(0, executed_count - 1)

    # Gate 1: Approval, hash, TTL, role, analysis_no, max 2 actions, actions_enabled, unresolved submitting
    approval_res = validate_approval_for_execution(
        incident=incident,
        action=action,
        approval=approval,
        approver_role=approver_role,
        now=ref_time,
        limits=policy.limits,
        actions_enabled=actions_enabled,
        executed_actions_count=executed_count,
        unresolved_submitting_on_target=unresolved_submitting,
    )
    if not approval_res.allowed:
        append_audit(
            session,
            incident_id=incident.id,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="action.blocked_approval_gate",
            payload={"action_id": action.id, "reason": approval_res.reason},
        )
        if IncidentStatus(incident_row.status) == IncidentStatus.EXECUTING:
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.needs_human",
                payload={"reason": approval_res.reason},
            )
        session.commit()
        return ExecutionOutcome(status="blocked", reason=approval_res.reason)

    # Gate 2: Allowlist + read back parent run to verify pipeline, partition & failed status (Hard Rule #3, H5)
    parent_pipeline: str | None = None
    parent_partition: str | None = None
    parent_run = None
    if action.type == ActionType.RETRY and not action.parent_run_id:
        reason = "Hành động retry thiếu parent_run_id."
        transition_incident(
            session,
            incident_row,
            IncidentStatus.NEEDS_HUMAN,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="incident.needs_human",
            payload={"action_id": action.id, "reason": reason},
        )
        session.commit()
        return ExecutionOutcome(status="blocked", reason=reason)

    if action.parent_run_id:
        parent_run = reader.get_run_info(action.parent_run_id)
        if parent_run is None:
            reason = f"Không đọc được run cha '{action.parent_run_id}' từ Dagster; từ chối gửi (fail closed)."
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.needs_human",
                payload={"action_id": action.id, "reason": reason},
            )
            session.commit()
            return ExecutionOutcome(status="blocked", reason=reason)
        if action.type == ActionType.RETRY and parent_run.status != "FAILURE":
            reason = f"Run cha '{action.parent_run_id}' đang ở trạng thái '{parent_run.status}', không còn lỗi."
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.needs_human",
                payload={"action_id": action.id, "reason": reason},
            )
            session.commit()
            return ExecutionOutcome(status="blocked", reason=reason)
        parent_pipeline = parent_run.pipeline_name
        parent_partition = parent_run.partition

    asset_key = str(action.params.get("asset_key") or "gold_daily_revenue") if action.type == ActionType.BACKFILL else None
    job_name = str(action.params.get("job_name")) if action.params.get("job_name") else None
    allow_res = check_allowlist(
        environment=action.environment,
        pipeline=action.pipeline,
        partitions=partitions,
        policy=policy.environments,
        job_name=job_name,
        asset_key=asset_key,
        parent_run_pipeline=parent_pipeline,
        parent_run_partition=parent_partition,
    )
    if not allow_res.allowed or allow_res.env_rule is None:
        append_audit(
            session,
            incident_id=incident.id,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="action.blocked_allowlist",
            payload={"action_id": action.id, "reason": allow_res.reason},
        )
        if IncidentStatus(incident_row.status) == IncidentStatus.EXECUTING:
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.needs_human",
                payload={"reason": allow_res.reason},
            )
        session.commit()
        return ExecutionOutcome(status="blocked", reason=allow_res.reason)

    # Pre-flight self-recovery check
    target_part = partitions[0] if partitions else None
    latest_mat = reader.get_latest_materialization(asset_key or "gold_daily_revenue", partition=target_part)
    if (
        action.status != ActionStatus.SUBMITTING
        and latest_mat is not None
        and latest_mat.timestamp > incident.opened_at
    ):
        checks = reader.get_asset_checks(asset_key or "gold_daily_revenue", partition=target_part)
        if all(c.passed for c in checks):
            action_row.status = ActionStatus.CANCELLED.value
            action_row.updated_at = ref_time
            release_action_targets(session, action.id)
            transition_incident(
                session,
                incident_row,
                IncidentStatus.SELF_RECOVERED,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.self_recovered",
                payload={"action_id": action.id, "run_id": latest_mat.run_id},
            )
            session.commit()
            return ExecutionOutcome(status="self_recovered", external_ref=latest_mat.run_id, reason="Pipeline đã tự phục hồi.")

    # Hard Rule #8: Dedup lookup by tag BEFORE submitting (NEVER blind resubmit!)
    try:
        existing_run = reader.find_run_by_action_tag(action.id)
        existing_bf = reader.find_backfill_by_action_tag(action.id) if action.type == ActionType.BACKFILL else None
    except Exception as exc:
        logger.error("Tag lookup failed for action=%s: %s", action.id, exc)
        if IncidentStatus(incident_row.status) == IncidentStatus.EXECUTING:
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.needs_human",
                payload={"action_id": action.id, "reason": f"Không kiểm tra được tag trước khi gửi: {exc}"},
            )
        session.commit()
        return ExecutionOutcome(status="needs_human", reason=f"Tag lookup failed: {exc}")

    existing_ref = (
        existing_run.run_id if existing_run is not None else (existing_bf.backfill_id if existing_bf is not None else None)
    )
    if existing_ref is not None:
        action_row.status = ActionStatus.SUBMITTED.value
        action_row.external_ref = existing_ref
        action_row.updated_at = ref_time
        append_audit(
            session,
            incident_id=incident.id,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="action.adopted_existing",
            payload={"action_id": action.id, "external_ref": existing_ref},
        )
        if IncidentStatus(incident_row.status) == IncidentStatus.EXECUTING:
            transition_incident(
                session,
                incident_row,
                IncidentStatus.VERIFYING,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.verifying",
                payload={"action_id": action.id, "external_ref": existing_ref, "adopted": True},
            )
            enqueue_job(session, incident_id=incident.id, kind=JobKind.VERIFY, payload={"action_id": action.id})
        session.commit()
        return ExecutionOutcome(status="adopted_existing", external_ref=existing_ref, reason="Adopted existing run/backfill via tag.")

    # Check active runs/backfills on the target before launching
    active_on_target = reader.find_active_runs_for_target(
        pipeline=action.pipeline,
        partition=target_part,
        target_key=target_keys[0],
    )
    if active_on_target:
        reason = f"Đang có {len(active_on_target)} run khác chạy trên cùng đích {action.pipeline}/{target_part}."
        if IncidentStatus(incident_row.status) == IncidentStatus.EXECUTING:
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.needs_human",
                payload={"action_id": action.id, "reason": reason},
            )
        session.commit()
        return ExecutionOutcome(status="needs_human", reason=reason)

    # Re-measure deterministic playbook condition right before submitting
    cond_ok, cond_reason = _recheck_playbook_condition(
        session, incident_row, action_row, reader=reader, probe=probe, partitions=partitions
    )
    if not cond_ok:
        append_audit(
            session,
            incident_id=incident.id,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="action.blocked_condition_changed",
            payload={"action_id": action.id, "reason": cond_reason},
        )
        if IncidentStatus(incident_row.status) == IncidentStatus.EXECUTING:
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="executor",
                event_type="incident.needs_human",
                payload={"reason": cond_reason},
            )
        session.commit()
        return ExecutionOutcome(status="blocked", reason=cond_reason)

    # Acquire DB target locks and commit 'submitting' BEFORE calling OrchestratorActor
    if action.status != ActionStatus.SUBMITTING:
        try:
            activate_action_targets(session, action.id, target_keys)
        except ConflictError as exc:
            session.rollback()
            return ExecutionOutcome(status="blocked", reason=str(exc))
        action_row.status = ActionStatus.SUBMITTING.value
        action_row.updated_at = ref_time
        append_audit(
            session,
            incident_id=incident.id,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="action.submitting",
            payload={
                "action_id": action.id,
                "action_hash": action.action_hash,
                "target_keys": target_keys,
                "approved_by": approval.user_id if approval else None,
            },
        )
        session.commit()

    # Attach 3 mandatory tags per Hard Rule #8
    tags = {
        "action_id": action.id,
        "incident_id": incident.id,
        "target_key": target_keys[0],
        "action_hash": action.action_hash[:16],
    }

    try:
        if action.type == ActionType.RETRY:
            if not action.parent_run_id:
                raise ValueError("Retry action missing parent_run_id")
            external_ref = actor.reexecute_run(
                dagster_url=allow_res.env_rule.dagster_url,
                parent_run_id=action.parent_run_id,
                strategy=str(action.params.get("strategy") or "FROM_FAILURE"),
                tags=tags,
            )
        else:
            external_ref = actor.launch_partition_backfill(
                dagster_url=allow_res.env_rule.dagster_url,
                asset_key=asset_key or "gold_daily_revenue",
                partition_names=partitions,
                tags=tags,
            )
    except Exception as exc:
        logger.error("Actor submission failed for action=%s: %s", action.id, exc)
        # Keep status='submitting' and active target lock to prevent blind re-submission!
        transition_incident(
            session,
            incident_row,
            IncidentStatus.NEEDS_HUMAN,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="action.submit_uncertain",
            payload={"action_id": action.id, "error": str(exc)},
        )
        session.commit()
        return ExecutionOutcome(status="needs_human", reason=f"Submit failed (target locked for reconciliation): {exc}")

    action_row.status = ActionStatus.SUBMITTED.value
    action_row.external_ref = external_ref
    action_row.updated_at = datetime.now(UTC)
    append_audit(
        session,
        incident_id=incident.id,
        actor_type=ActorType.SYSTEM,
        actor_id="executor",
        event_type="action.submitted",
        payload={
            "action_id": action.id,
            "action_hash": action.action_hash,
            "external_ref": external_ref,
            "approved_by": approval.user_id if approval else None,
            "tags": tags,
        },
    )
    if IncidentStatus(incident_row.status) == IncidentStatus.EXECUTING:
        transition_incident(
            session,
            incident_row,
            IncidentStatus.VERIFYING,
            actor_type=ActorType.SYSTEM,
            actor_id="executor",
            event_type="incident.verifying",
            payload={"action_id": action.id, "external_ref": external_ref},
        )
        # M10: Enqueue verify job in the SAME transaction as VERIFYING transition
        enqueue_job(session, incident_id=incident.id, kind=JobKind.VERIFY, payload={"action_id": action.id})
    session.commit()
    return ExecutionOutcome(status="submitted", external_ref=external_ref, reason="ok")


def resolve_confirmed_cause(cause_str: str | None) -> Cause | None:
    if not cause_str:
        return None
    try:
        return Cause(cause_str)
    except ValueError:
        return None
