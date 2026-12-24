"""System status, worker heartbeat, daily LLM budget, and /ready endpoints."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from src.auth.deps import get_app_settings, get_current_user, get_db
from src.config import Settings
from src.db.repository import get_daily_llm_cost_usd
from src.db.tables import SystemAlertRow, UserRow, WorkerStateRow
from src.domain.policy import load_policies

router = APIRouter(tags=["system"])


class WorkerHeartbeatResponse(BaseModel):
    worker_id: str
    heartbeat_at: datetime
    age_seconds: int
    status: str  # healthy | stale | offline


class AlertResponse(BaseModel):
    id: str
    source: str
    severity: str
    message: str
    active: bool
    created_at: datetime


class SystemStatusResponse(BaseModel):
    workers: list[WorkerHeartbeatResponse]
    worker_healthy: bool
    alerts: list[AlertResponse]
    daily_llm_cost_usd: float
    daily_llm_budget_usd: float
    policy_version: str
    actions_enabled: bool


@router.get("/ready")
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        ) from exc
    return {"status": "ready"}


@router.get("/api/system/status", response_model=SystemStatusResponse)
def system_status(
    _user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> SystemStatusResponse:
    policy = load_policies(settings.policy_dir)
    now = datetime.now(UTC)

    worker_rows = db.scalars(select(WorkerStateRow).order_by(WorkerStateRow.heartbeat_at.desc())).all()
    workers: list[WorkerHeartbeatResponse] = []
    any_healthy = False
    for row in worker_rows:
        hb = row.heartbeat_at if row.heartbeat_at.tzinfo is not None else row.heartbeat_at.replace(tzinfo=UTC)
        age = max(0, int((now - hb).total_seconds()))
        is_ok = age <= settings.worker_heartbeat_stale_seconds
        if is_ok:
            any_healthy = True
        workers.append(
            WorkerHeartbeatResponse(
                worker_id=row.worker_id,
                heartbeat_at=hb,
                age_seconds=age,
                status="healthy" if is_ok else "stale",
            )
        )

    alert_rows = db.scalars(
        select(SystemAlertRow).where(SystemAlertRow.active.is_(True)).order_by(SystemAlertRow.created_at.desc())
    ).all()
    alerts = [
        AlertResponse(
            id=a.id,
            source=a.source,
            severity=a.severity,
            message=a.message,
            active=a.active,
            created_at=a.created_at,
        )
        for a in alert_rows
    ]

    return SystemStatusResponse(
        workers=workers,
        worker_healthy=any_healthy,
        alerts=alerts,
        daily_llm_cost_usd=get_daily_llm_cost_usd(db, now),
        daily_llm_budget_usd=policy.limits.max_usd_per_day,
        policy_version=policy.limits.policy_version,
        actions_enabled=settings.actions_enabled,
    )
