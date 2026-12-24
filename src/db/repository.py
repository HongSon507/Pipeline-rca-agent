"""Repository helpers enforcing atomic audit writes, optimistic locking, and target locks."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.db.tables import (
    ActionRow,
    ActionTargetRow,
    ApprovalRow,
    AuditEventRow,
    EvidenceRow,
    HypothesisRow,
    IncidentRow,
    JobRow,
    LlmUsageLedgerRow,
    PipelineSnapshotRow,
    SystemAlertRow,
    WorkerStateRow,
)
from src.domain.models import (
    ACTIVE_ACTION_STATUSES,
    Action,
    ActionStatus,
    ActionType,
    ActorType,
    Approval,
    AuditEvent,
    Cause,
    Citation,
    DecisionType,
    Evidence,
    EvidenceKind,
    FreshnessStatus,
    Hypothesis,
    Incident,
    IncidentKind,
    IncidentStatus,
    Job,
    JobKind,
    JobStatus,
    PipelineSnapshot,
    SystemAlert,
    WorkerState,
)
from src.domain.state_machine import assert_transition


class OptimisticLockError(RuntimeError):
    """Raised when an incident version check fails."""


class ConflictError(RuntimeError):
    """Raised when a uniqueness/target/approval constraint conflicts."""


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def to_incident(row: IncidentRow) -> Incident:
    return Incident(
        id=row.id,
        fingerprint=row.fingerprint,
        environment=row.environment,
        pipeline=row.pipeline,
        kind=IncidentKind(row.kind),
        parent_incident_id=row.parent_incident_id,
        status=IncidentStatus(row.status),
        version=row.version,
        run_id=row.run_id,
        partition=row.partition,
        error_signature=row.error_signature,
        occurrences=row.occurrences,
        llm_calls=row.llm_calls,
        cost_usd=float(row.cost_usd),
        budget_bumps_used=row.budget_bumps_used,
        analysis_no=row.analysis_no,
        confirmed_cause=Cause(row.confirmed_cause) if row.confirmed_cause else None,
        opened_at=_as_utc(row.opened_at) or datetime.now(UTC),
        closed_at=_as_utc(row.closed_at),
    )


def to_evidence(row: EvidenceRow) -> Evidence:
    return Evidence(
        id=row.id,
        incident_id=row.incident_id,
        kind=EvidenceKind(row.kind),
        source_ref=row.source_ref,
        content=row.content,
        content_sha256=row.content_sha256,
        truncated=row.truncated,
        collected_at=_as_utc(row.collected_at) or datetime.now(UTC),
    )


def to_hypothesis(row: HypothesisRow) -> Hypothesis:
    citations = tuple(
        Citation(evidence_id=c["evidence_id"], quote=c["quote"]) for c in (row.citations_json or [])
    )
    return Hypothesis(
        id=row.id,
        incident_id=row.incident_id,
        analysis_no=row.analysis_no,
        rank=row.rank,
        cause=Cause(row.cause),
        summary=row.summary,
        citations=citations,
        confidence=float(row.confidence),
        missing_evidence=row.missing_evidence,
        model=row.model,
        prompt_version=row.prompt_version,
    )


def to_action(row: ActionRow) -> Action:
    return Action(
        id=row.id,
        incident_id=row.incident_id,
        hypothesis_id=row.hypothesis_id,
        analysis_no=row.analysis_no,
        type=ActionType(row.type),
        environment=row.environment,
        pipeline=row.pipeline,
        params=dict(row.params_json or {}),
        parent_run_id=row.parent_run_id,
        code_version=row.code_version,
        policy_version=row.policy_version,
        action_hash=row.action_hash,
        status=ActionStatus(row.status),
        external_ref=row.external_ref,
        condition_matched=row.condition_matched,
    )


def to_approval(row: ApprovalRow) -> Approval:
    return Approval(
        id=row.id,
        action_id=row.action_id,
        action_hash=row.action_hash,
        decision=DecisionType(row.decision),
        user_id=row.user_id,
        reason=row.reason,
        decided_at=_as_utc(row.decided_at) or datetime.now(UTC),
        expires_at=_as_utc(row.expires_at) or datetime.now(UTC),
    )


def to_audit(row: AuditEventRow) -> AuditEvent:
    return AuditEvent(
        seq=row.seq,
        incident_id=row.incident_id,
        actor_type=ActorType(row.actor_type),
        actor_id=row.actor_id,
        event_type=row.event_type,
        payload=dict(row.payload_json or {}),
        created_at=_as_utc(row.created_at) or datetime.now(UTC),
    )


def to_job(row: JobRow) -> Job:
    return Job(
        id=row.id,
        incident_id=row.incident_id,
        kind=JobKind(row.kind),
        status=JobStatus(row.status),
        payload=dict(row.payload_json or {}),
        lease_owner=row.lease_owner,
        lease_expires_at=_as_utc(row.lease_expires_at),
        attempts=row.attempts,
        last_error=row.last_error,
        created_at=_as_utc(row.created_at) or datetime.now(UTC),
        updated_at=_as_utc(row.updated_at) or datetime.now(UTC),
    )


def to_worker_state(row: WorkerStateRow) -> WorkerState:
    return WorkerState(
        worker_id=row.worker_id,
        heartbeat_at=_as_utc(row.heartbeat_at) or datetime.now(UTC),
        poll_cursor=dict(row.poll_cursor_json or {}),
        status=row.status,
    )


def to_pipeline_snapshot(row: PipelineSnapshotRow) -> PipelineSnapshot:
    return PipelineSnapshot(
        environment=row.environment,
        pipeline=row.pipeline,
        target_asset=row.target_asset,
        last_run_id=row.last_run_id,
        last_run_status=row.last_run_status,
        last_materialized_at=_as_utc(row.last_materialized_at),
        freshness_status=FreshnessStatus(row.freshness_status),
        open_incidents_count=row.open_incidents_count,
        updated_at=_as_utc(row.updated_at) or datetime.now(UTC),
    )


def to_system_alert(row: SystemAlertRow) -> SystemAlert:
    return SystemAlert(
        id=row.id,
        source=row.source,
        severity=row.severity,
        message=row.message,
        active=row.active,
        created_at=_as_utc(row.created_at) or datetime.now(UTC),
        resolved_at=_as_utc(row.resolved_at),
    )


def append_audit(
    session: Session,
    *,
    incident_id: str | None,
    actor_type: ActorType,
    actor_id: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
) -> AuditEventRow:
    """Append an immutable audit event within the caller's active transaction."""
    row = AuditEventRow(
        incident_id=incident_id,
        actor_type=actor_type.value,
        actor_id=actor_id,
        event_type=event_type,
        payload_json=dict(payload or {}),
        created_at=datetime.now(UTC),
    )
    session.add(row)
    session.flush()
    return row


def transition_incident(
    session: Session,
    incident_row: IncidentRow,
    target_status: IncidentStatus,
    *,
    actor_type: ActorType,
    actor_id: str,
    event_type: str,
    payload: dict[str, Any] | None = None,
    expected_version: int | None = None,
    confirmed_cause: Cause | None = None,
) -> IncidentRow:
    """Validate transition, update status/version, and append audit in the same transaction."""
    current = IncidentStatus(incident_row.status)
    assert_transition(current, target_status)
    if expected_version is not None and incident_row.version != expected_version:
        raise OptimisticLockError(
            f"Incident {incident_row.id} version mismatch: expected {expected_version}, got {incident_row.version}"
        )
    incident_row.status = target_status.value
    incident_row.version += 1
    if confirmed_cause is not None:
        incident_row.confirmed_cause = confirmed_cause.value
    if target_status in {IncidentStatus.RESOLVED, IncidentStatus.SELF_RECOVERED, IncidentStatus.CLOSED}:
        incident_row.closed_at = datetime.now(UTC)

    audit_payload = {"from": current.value, "to": target_status.value, **(payload or {})}
    append_audit(
        session,
        incident_id=incident_row.id,
        actor_type=actor_type,
        actor_id=actor_id,
        event_type=event_type,
        payload=audit_payload,
    )
    session.flush()
    return incident_row


def get_daily_llm_cost_usd(session: Session, now: datetime | None = None) -> float:
    ref = _as_utc(now) or datetime.now(UTC)
    day_start = ref.replace(hour=0, minute=0, second=0, microsecond=0)
    rows = session.scalars(select(LlmUsageLedgerRow).where(LlmUsageLedgerRow.created_at >= day_start)).all()
    total = 0.0
    for row in rows:
        total += float(row.actual_usd if row.actual_usd is not None else row.reserved_usd)
    return round(total, 6)


def reserve_llm_budget(
    session: Session,
    incident_row: IncidentRow,
    *,
    reserved_usd: float,
    model: str,
) -> LlmUsageLedgerRow:
    """Increment llm_calls and reserve max cost BEFORE calling the LLM (Hard Rule #5)."""
    incident_row.llm_calls += 1
    incident_row.cost_usd = round(float(incident_row.cost_usd) + reserved_usd, 6)
    ledger = LlmUsageLedgerRow(
        incident_id=incident_row.id,
        reserved_usd=reserved_usd,
        actual_usd=None,
        model=model,
        created_at=datetime.now(UTC),
    )
    session.add(ledger)
    append_audit(
        session,
        incident_id=incident_row.id,
        actor_type=ActorType.AGENT,
        actor_id="rca-agent",
        event_type="llm.budget_reserved",
        payload={"llm_calls": incident_row.llm_calls, "reserved_usd": reserved_usd, "model": model},
    )
    session.flush()
    return ledger


def finalize_llm_budget(
    session: Session,
    incident_row: IncidentRow,
    ledger: LlmUsageLedgerRow,
    *,
    actual_usd: float,
) -> None:
    """Reconcile reserved cost down/up to actual cost after LLM call returns."""
    delta = actual_usd - float(ledger.reserved_usd)
    ledger.actual_usd = actual_usd
    incident_row.cost_usd = max(0.0, round(float(incident_row.cost_usd) + delta, 6))
    session.flush()


def has_unresolved_submitting_on_target(session: Session, target_key: str) -> bool:
    """Return True if any action with status='submitting' holds target_key (Hard Rule #8)."""
    stmt = (
        select(ActionRow.id)
        .join(ActionTargetRow, ActionTargetRow.action_id == ActionRow.id)
        .where(
            ActionTargetRow.target_key == target_key,
            ActionRow.status == ActionStatus.SUBMITTING.value,
        )
        .limit(1)
    )
    return session.scalar(stmt) is not None


def activate_action_targets(session: Session, action_id: str, target_keys: list[str]) -> None:
    """Acquire active target locks in DB (raises ConflictError if another active action holds a key)."""
    try:
        for key in target_keys:
            session.add(
                ActionTargetRow(
                    action_id=action_id,
                    target_key=key,
                    active=True,
                    created_at=datetime.now(UTC),
                )
            )
        session.flush()
    except IntegrityError as exc:
        raise ConflictError(f"Another active action already holds one of targets: {target_keys}") from exc


def release_action_targets(session: Session, action_id: str) -> None:
    rows = session.scalars(
        select(ActionTargetRow).where(ActionTargetRow.action_id == action_id, ActionTargetRow.active.is_(True))
    ).all()
    for row in rows:
        row.active = False
    session.flush()


def enqueue_job(
    session: Session,
    *,
    incident_id: str,
    kind: JobKind,
    payload: dict[str, Any] | None = None,
) -> JobRow:
    now = datetime.now(UTC)
    row = JobRow(
        id=f"job-{uuid.uuid4().hex[:12]}",
        incident_id=incident_id,
        kind=kind.value,
        status=JobStatus.PENDING.value,
        payload_json=dict(payload or {}),
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    session.flush()
    return row


def claim_next_job(session: Session, worker_id: str, lease_seconds: int = 120) -> JobRow | None:
    """Atomically claim a pending job or recover an expired lease (C3)."""
    from sqlalchemy import update

    now = datetime.now(UTC)
    dialect = session.get_bind().dialect.name
    cond = (JobRow.status == JobStatus.PENDING.value) | (
        (JobRow.status == JobStatus.RUNNING.value) & (JobRow.lease_expires_at < now)
    )
    stmt = select(JobRow).where(cond).order_by(JobRow.created_at.asc()).limit(1)
    if dialect == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)

    candidate = session.scalar(stmt)
    if candidate is None:
        return None

    lease_until = now + timedelta(seconds=lease_seconds)
    result = session.execute(
        update(JobRow)
        .where(
            JobRow.id == candidate.id,
            (JobRow.status == JobStatus.PENDING.value)
            | ((JobRow.status == JobStatus.RUNNING.value) & (JobRow.lease_expires_at < now)),
        )
        .values(
            status=JobStatus.RUNNING.value,
            lease_owner=worker_id,
            lease_expires_at=lease_until,
            attempts=JobRow.attempts + 1,
            updated_at=now,
        )
    )
    if result.rowcount != 1:
        session.rollback()
        return None
    session.flush()
    session.refresh(candidate)
    return candidate


def count_active_actions_for_incident(session: Session, incident_id: str) -> int:
    statuses = [s.value for s in ACTIVE_ACTION_STATUSES | {ActionStatus.SUCCEEDED, ActionStatus.FAILED}]
    return int(
        session.scalar(
            select(func.count(ActionRow.id)).where(
                ActionRow.incident_id == incident_id,
                ActionRow.status.in_(statuses),
            )
        )
        or 0
    )
