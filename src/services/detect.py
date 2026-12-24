"""Incident detection service: failed runs, data_late SLAs, check_failed, parent linking."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.db.repository import append_audit, enqueue_job
from src.db.tables import IncidentRow, PipelineSnapshotRow, SystemAlertRow, WorkerStateRow
from src.domain.hashing import sha256_text
from src.domain.models import (
    ActorType,
    ExpectationsPolicy,
    FreshnessStatus,
    IncidentKind,
    IncidentStatus,
    JobKind,
)
from src.orchestrator.ports import OrchestratorReader
from src.services.redact import redact_secrets

logger = logging.getLogger(__name__)

_OPEN_STATUSES = [
    IncidentStatus.COLLECTING.value,
    IncidentStatus.ANALYZING.value,
    IncidentStatus.AWAITING_APPROVAL.value,
    IncidentStatus.EXECUTING.value,
    IncidentStatus.VERIFYING.value,
    IncidentStatus.NEEDS_HUMAN.value,
]


def _make_fingerprint(environment: str, pipeline: str, kind: IncidentKind, partition: str | None, sig: str) -> str:
    return sha256_text(f"{environment}|{pipeline}|{kind.value}|{partition or ''}|{sig}")[:32]


def _get_or_create_worker_state(session: Session, worker_id: str, now: datetime) -> WorkerStateRow:
    row = session.get(WorkerStateRow, worker_id)
    if row is None:
        row = WorkerStateRow(worker_id=worker_id, heartbeat_at=now, poll_cursor_json={}, status="healthy")
        session.add(row)
        session.flush()
    return row


def _record_system_alert(session: Session, source: str, message: str, now: datetime) -> None:
    existing = session.scalar(
        select(SystemAlertRow).where(SystemAlertRow.source == source, SystemAlertRow.active.is_(True))
    )
    if existing is not None:
        existing.message = message
        return
    session.add(
        SystemAlertRow(
            id=f"alert-{uuid.uuid4().hex[:10]}",
            source=source,
            severity="error",
            message=message,
            active=True,
            created_at=now,
        )
    )
    append_audit(
        session,
        incident_id=None,
        actor_type=ActorType.SYSTEM,
        actor_id="detector",
        event_type="system.alert_opened",
        payload={"source": source, "message": message},
    )


def _resolve_system_alert(session: Session, source: str, now: datetime) -> None:
    existing = session.scalars(
        select(SystemAlertRow).where(SystemAlertRow.source == source, SystemAlertRow.active.is_(True))
    ).all()
    for alert in existing:
        alert.active = False
        alert.resolved_at = now


def _open_or_bump_incident(
    session: Session,
    *,
    environment: str,
    pipeline: str,
    kind: IncidentKind,
    run_id: str | None,
    partition: str | None,
    error_signature: str,
    parent_incident_id: str | None,
    now: datetime,
) -> tuple[IncidentRow, bool]:
    fp = _make_fingerprint(environment, pipeline, kind, partition, error_signature)
    existing = session.scalar(
        select(IncidentRow).where(IncidentRow.fingerprint == fp, IncidentRow.status.in_(_OPEN_STATUSES))
    )
    if existing is not None:
        existing.occurrences += 1
        if run_id:
            existing.run_id = run_id
        session.flush()
        return existing, False

    row = IncidentRow(
        id=f"inc-{uuid.uuid4().hex[:10]}",
        fingerprint=fp,
        environment=environment,
        pipeline=pipeline,
        kind=kind.value,
        parent_incident_id=parent_incident_id,
        status=IncidentStatus.COLLECTING.value,
        version=1,
        run_id=run_id,
        partition=partition,
        error_signature=error_signature,
        occurrences=1,
        llm_calls=0,
        cost_usd=0.0,
        budget_bumps_used=0,
        analysis_no=1,
        opened_at=now,
    )
    session.add(row)
    session.flush()
    append_audit(
        session,
        incident_id=row.id,
        actor_type=ActorType.SYSTEM,
        actor_id="detector",
        event_type="incident.opened",
        payload={
            "kind": kind.value,
            "pipeline": pipeline,
            "environment": environment,
            "partition": partition,
            "run_id": run_id,
            "parent_incident_id": parent_incident_id,
        },
    )
    enqueue_job(session, incident_id=row.id, kind=JobKind.COLLECT, payload={"analysis_no": 1})
    return row, True


def _find_open_parent_incident(session: Session, environment: str, upstream_assets: tuple[str, ...]) -> str | None:
    if not upstream_assets:
        return None
    open_rows = session.scalars(
        select(IncidentRow).where(
            IncidentRow.environment == environment,
            IncidentRow.status.in_(_OPEN_STATUSES),
        )
    ).all()
    for row in open_rows:
        if row.error_signature and any(asset in row.error_signature for asset in upstream_assets):
            return row.id
    return None


def detect_once(
    session: Session,
    *,
    worker_id: str,
    reader: OrchestratorReader,
    expectations: ExpectationsPolicy,
    now: datetime | None = None,
    overlap_seconds: int = 30,
) -> dict[str, object]:
    """Run one detection cycle with overlap lookback, dedup, data_late, and check_failed checks."""
    ref_time = now or datetime.now(UTC)
    ws = _get_or_create_worker_state(session, worker_id, ref_time)
    cursor = dict(ws.poll_cursor_json or {})
    since_iso = cursor.get("last_poll_iso")
    since = (
        datetime.fromisoformat(since_iso) - timedelta(seconds=overlap_seconds)
        if isinstance(since_iso, str)
        else ref_time - timedelta(hours=24)
    )

    alert_source = "dagster_connection"
    try:
        recent_runs = reader.list_recent_runs(limit=100, since=since)
    except Exception as exc:
        logger.error("Dagster connection failed during detect: %s", exc)
        # Preserve cursor watermark! Raise ONE system alert instead of incident storm.
        _record_system_alert(session, alert_source, f"Mất kết nối Dagster: {exc}", ref_time)
        ws.heartbeat_at = ref_time
        ws.status = "degraded"
        session.commit()
        return {"opened": [], "alerted": True, "cursor_preserved": True}

    _resolve_system_alert(session, alert_source, ref_time)
    opened_ids: list[str] = []

    exp_by_pipeline = {(e.environment, e.pipeline): e for e in expectations.expectations}

    # 1. Failed runs
    for run in recent_runs:
        if run.status != "FAILURE":
            continue
        env = run.tags.get("environment", "sandbox")
        exp = exp_by_pipeline.get((env, run.pipeline_name))
        parent_id = _find_open_parent_incident(session, env, exp.upstream_assets) if exp else None
        sig = redact_secrets((run.error_message or f"run_failed:{run.pipeline_name}")[:160])
        inc, created = _open_or_bump_incident(
            session,
            environment=env,
            pipeline=run.pipeline_name,
            kind=IncidentKind.RUN_FAILED,
            run_id=run.run_id,
            partition=run.partition,
            error_signature=sig,
            parent_incident_id=parent_id,
            now=ref_time,
        )
        if created:
            opened_ids.append(inc.id)

    # 2. Freshness / data_late & asset check failures (even when no run failed or ran!)
    for exp in expectations.expectations:
        latest_mat = reader.get_latest_materialization(exp.target_asset)
        checks = reader.get_asset_checks(exp.target_asset)
        parent_id = _find_open_parent_incident(session, exp.environment, exp.upstream_assets)

        freshness = FreshnessStatus.HEALTHY
        if latest_mat is None:
            freshness = FreshnessStatus.DEGRADED
            expected_part = ref_time.date().isoformat()
            inc, created = _open_or_bump_incident(
                session,
                environment=exp.environment,
                pipeline=exp.pipeline,
                kind=IncidentKind.DATA_LATE,
                run_id=None,
                partition=expected_part,
                error_signature=f"missing_materialization:{exp.target_asset}",
                parent_incident_id=parent_id,
                now=ref_time,
            )
            if created:
                opened_ids.append(inc.id)
        else:
            mat_ts = latest_mat.timestamp if latest_mat.timestamp.tzinfo else latest_mat.timestamp.replace(tzinfo=UTC)
            lag_minutes = (ref_time - mat_ts).total_seconds() / 60.0
            if lag_minutes > exp.max_freshness_lag_minutes:
                freshness = FreshnessStatus.DEGRADED
                inc, created = _open_or_bump_incident(
                    session,
                    environment=exp.environment,
                    pipeline=exp.pipeline,
                    kind=IncidentKind.DATA_LATE,
                    run_id=latest_mat.run_id,
                    partition=latest_mat.partition or ref_time.date().isoformat(),
                    error_signature=f"data_late:{exp.target_asset}",
                    parent_incident_id=parent_id,
                    now=ref_time,
                )
                if created:
                    opened_ids.append(inc.id)

        failed_checks = [c for c in checks if not c.passed]
        if failed_checks:
            freshness = FreshnessStatus.DEGRADED
            first_fail = failed_checks[0]
            inc, created = _open_or_bump_incident(
                session,
                environment=exp.environment,
                pipeline=exp.pipeline,
                kind=IncidentKind.CHECK_FAILED,
                run_id=first_fail.run_id,
                partition=latest_mat.partition if latest_mat else ref_time.date().isoformat(),
                error_signature=f"check_failed:{first_fail.check_name}",
                parent_incident_id=parent_id,
                now=ref_time,
            )
            if created:
                opened_ids.append(inc.id)

        # Update pipeline_snapshots for GET /api/pipelines
        latest_run = next((r for r in recent_runs if r.pipeline_name == exp.pipeline), None)
        snap = session.get(PipelineSnapshotRow, (exp.environment, exp.pipeline))
        if snap is None:
            snap = PipelineSnapshotRow(
                environment=exp.environment,
                pipeline=exp.pipeline,
                target_asset=exp.target_asset,
                updated_at=ref_time,
            )
            session.add(snap)
        snap.target_asset = exp.target_asset
        if latest_run is not None:
            snap.last_run_id = latest_run.run_id
            snap.last_run_status = latest_run.status
            if latest_run.status == "FAILURE":
                freshness = FreshnessStatus.DEGRADED
        if latest_mat is not None:
            snap.last_materialized_at = latest_mat.timestamp
        snap.freshness_status = freshness.value
        snap.updated_at = ref_time

    # Update cursor watermark ONLY after successful poll
    cursor["last_poll_iso"] = ref_time.isoformat()
    ws.poll_cursor_json = cursor
    ws.heartbeat_at = ref_time
    ws.status = "healthy"
    session.commit()
    return {"opened": opened_ids, "alerted": False, "cursor_preserved": False}
