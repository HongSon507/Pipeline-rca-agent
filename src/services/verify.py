"""Post-execution verification service confirming run/backfill recovery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session

from src.db.repository import append_audit, release_action_targets, transition_incident
from src.db.tables import ActionRow, IncidentRow
from src.domain.models import ActionStatus, ActionType, ActorType, IncidentStatus, LimitsPolicy
from src.orchestrator.ports import OrchestratorReader


@dataclass(frozen=True)
class VerifyOutcome:
    status: str  # resolved | still_running | needs_human
    reason: str


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def verify_action_recovery(
    session: Session,
    *,
    action_id: str,
    reader: OrchestratorReader,
    limits: LimitsPolicy,
    now: datetime | None = None,
) -> VerifyOutcome:
    """Verify run or all backfill partitions succeeded, materialized fresh, and passed checks."""
    ref_time = now or datetime.now(UTC)
    action_row = session.get(ActionRow, action_id)
    if action_row is None or not action_row.external_ref:
        return VerifyOutcome(status="needs_human", reason="Missing action or external_ref")
    incident_row = session.get(IncidentRow, action_row.incident_id)
    if incident_row is None:
        return VerifyOutcome(status="needs_human", reason="Missing incident")

    deadline = _as_utc(action_row.updated_at) + timedelta(minutes=limits.verify_timeout_minutes)
    if ref_time > deadline:
        # H3: Keep target lock active on timeout while run/backfill may still be executing in Dagster!
        transition_incident(
            session,
            incident_row,
            IncidentStatus.NEEDS_HUMAN,
            actor_type=ActorType.SYSTEM,
            actor_id="verifier",
            event_type="verify.timeout",
            payload={
                "action_id": action_row.id,
                "external_ref": action_row.external_ref,
                "target_kept_locked": True,
            },
        )
        session.commit()
        return VerifyOutcome(status="needs_human", reason="Verification timed out (target kept locked)")

    params = action_row.params_json or {}
    partitions = [str(p) for p in params.get("partitions", [])] or (
        [incident_row.partition] if incident_row.partition else []
    )
    target_asset = str(params.get("asset_key") or "gold_daily_revenue")

    if action_row.type == ActionType.RETRY.value:
        run = reader.get_run_info(action_row.external_ref)
        if run is None:
            return VerifyOutcome(status="still_running", reason="Waiting for retry run metadata")
        if run.status in {"NOT_STARTED", "QUEUED", "STARTING", "STARTED", "CANCELING", "CANCELLING"}:
            return VerifyOutcome(status="still_running", reason=f"Retry run status={run.status}")
        if run.status != "SUCCESS":
            action_row.status = ActionStatus.FAILED.value
            action_row.updated_at = ref_time
            release_action_targets(session, action_row.id)
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="verifier",
                event_type="verify.failed",
                payload={"action_id": action_row.id, "run_status": run.status},
            )
            session.commit()
            return VerifyOutcome(status="needs_human", reason=f"Retry run ended with {run.status}")
    else:
        bf = reader.find_backfill_by_action_tag(action_row.id)
        if bf is None:
            return VerifyOutcome(status="still_running", reason="Waiting for backfill status")
        if bf.status in {"REQUESTED", "STARTED", "IN_PROGRESS", "CANCELING", "CANCELLING", "FAILING", "NOT_STARTED"}:
            return VerifyOutcome(status="still_running", reason=f"Backfill status={bf.status}")
        if bf.status not in {"COMPLETED", "COMPLETED_SUCCESS"}:
            action_row.status = ActionStatus.FAILED.value
            action_row.updated_at = ref_time
            release_action_targets(session, action_row.id)
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="verifier",
                event_type="verify.failed",
                payload={"action_id": action_row.id, "backfill_status": bf.status},
            )
            session.commit()
            return VerifyOutcome(status="needs_human", reason=f"Backfill ended with {bf.status}")

    # Verify fresh materialization AND asset checks passed for every target partition
    opened_at = _as_utc(incident_row.opened_at)
    check_parts = partitions or [None]
    for part in check_parts:
        mat = reader.get_latest_materialization(target_asset, partition=part)
        if mat is None or _as_utc(mat.timestamp) < opened_at:
            reason = f"Chưa có materialization mới cho {target_asset}/{part}."
            action_row.status = ActionStatus.FAILED.value
            action_row.updated_at = ref_time
            release_action_targets(session, action_row.id)
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="verifier",
                event_type="verify.missing_materialization",
                payload={"action_id": action_row.id, "asset": target_asset, "partition": part},
            )
            session.commit()
            return VerifyOutcome(status="needs_human", reason=reason)
        checks = reader.get_asset_checks(target_asset, partition=part)
        if any(not c.passed for c in checks):
            failed = [c.check_name for c in checks if not c.passed]
            reason = f"Asset check thất bại sau phục hồi: {failed}."
            action_row.status = ActionStatus.FAILED.value
            action_row.updated_at = ref_time
            release_action_targets(session, action_row.id)
            transition_incident(
                session,
                incident_row,
                IncidentStatus.NEEDS_HUMAN,
                actor_type=ActorType.SYSTEM,
                actor_id="verifier",
                event_type="verify.checks_failed",
                payload={"action_id": action_row.id, "failed_checks": failed},
            )
            session.commit()
            return VerifyOutcome(status="needs_human", reason=reason)

    action_row.status = ActionStatus.SUCCEEDED.value
    action_row.updated_at = ref_time
    release_action_targets(session, action_row.id)
    append_audit(
        session,
        incident_id=incident_row.id,
        actor_type=ActorType.SYSTEM,
        actor_id="verifier",
        event_type="action.succeeded",
        payload={"action_id": action_row.id, "external_ref": action_row.external_ref},
    )
    transition_incident(
        session,
        incident_row,
        IncidentStatus.RESOLVED,
        actor_type=ActorType.SYSTEM,
        actor_id="verifier",
        event_type="incident.resolved",
        payload={"action_id": action_row.id, "external_ref": action_row.external_ref},
    )
    session.commit()
    return VerifyOutcome(status="resolved", reason="Verified run/backfill green, fresh materialization, and checks passed.")
