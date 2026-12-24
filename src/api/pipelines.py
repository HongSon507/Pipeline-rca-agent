"""Pipeline health overview endpoint (GET /api/pipelines)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.auth.deps import get_current_user, get_db
from src.db.tables import IncidentRow, PipelineSnapshotRow, UserRow
from src.domain.models import IncidentStatus

router = APIRouter(prefix="/api/pipelines", tags=["pipelines"])

_OPEN_STATUSES = [
    IncidentStatus.COLLECTING.value,
    IncidentStatus.ANALYZING.value,
    IncidentStatus.AWAITING_APPROVAL.value,
    IncidentStatus.EXECUTING.value,
    IncidentStatus.VERIFYING.value,
    IncidentStatus.NEEDS_HUMAN.value,
]


class PipelineSummaryResponse(BaseModel):
    environment: str
    pipeline: str
    target_asset: str
    last_run_id: str | None
    last_run_status: str | None
    last_materialized_at: datetime | None
    freshness_status: str
    open_incidents_count: int
    updated_at: datetime


@router.get("", response_model=list[PipelineSummaryResponse])
def list_pipelines(
    _user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PipelineSummaryResponse]:
    snapshots = db.scalars(
        select(PipelineSnapshotRow).order_by(PipelineSnapshotRow.environment.asc(), PipelineSnapshotRow.pipeline.asc())
    ).all()
    out: list[PipelineSummaryResponse] = []
    for snap in snapshots:
        open_count = int(
            db.scalar(
                select(func.count(IncidentRow.id)).where(
                    IncidentRow.environment == snap.environment,
                    IncidentRow.pipeline == snap.pipeline,
                    IncidentRow.status.in_(_OPEN_STATUSES),
                )
            )
            or 0
        )
        out.append(
            PipelineSummaryResponse(
                environment=snap.environment,
                pipeline=snap.pipeline,
                target_asset=snap.target_asset,
                last_run_id=snap.last_run_id,
                last_run_status=snap.last_run_status,
                last_materialized_at=snap.last_materialized_at,
                freshness_status=snap.freshness_status,
                open_incidents_count=open_count,
                updated_at=snap.updated_at,
            )
        )
    return out
