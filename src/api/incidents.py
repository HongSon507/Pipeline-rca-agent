"""Incident, timeline, approval decision, reanalyze, budget-bump, and close endpoints.

SECURITY: This module MUST NOT import Dagster or LLM clients.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.auth.deps import get_app_settings, get_current_user, get_db, require_on_call
from src.auth.sessions import rate_limiter
from src.config import Settings
from src.db.repository import (
    append_audit,
    enqueue_job,
    has_unresolved_submitting_on_target,
    release_action_targets,
    transition_incident,
)
from src.db.tables import (
    ActionRow,
    ActionTargetRow,
    ApprovalRow,
    AuditEventRow,
    EvidenceRow,
    HypothesisRow,
    IncidentRow,
    UserRow,
)
from src.domain.hashing import compute_action_hash, compute_target_key
from src.domain.models import (
    ActionStatus,
    ActorType,
    Cause,
    DecisionType,
    IncidentStatus,
    JobKind,
)
from src.domain.policy import load_policies

router = APIRouter(prefix="/api", tags=["incidents"])


class CitationDTO(BaseModel):
    evidence_id: str
    quote: str


class EvidenceDTO(BaseModel):
    id: str
    incident_id: str
    kind: str
    source_ref: str
    content: str
    content_sha256: str
    truncated: bool
    collected_at: datetime


class HypothesisDTO(BaseModel):
    id: str
    analysis_no: int
    rank: int
    cause: str
    summary: str
    citations: list[CitationDTO]
    confidence: float
    missing_evidence: str
    model: str
    prompt_version: str


class ActionDTO(BaseModel):
    id: str
    incident_id: str
    hypothesis_id: str | None
    analysis_no: int
    type: str
    environment: str
    pipeline: str
    params: dict[str, Any]
    parent_run_id: str | None
    code_version: str | None
    policy_version: str
    action_hash: str
    status: str
    external_ref: str | None
    condition_matched: str | None
    created_at: datetime
    updated_at: datetime


class ApprovalDTO(BaseModel):
    id: str
    action_id: str
    action_hash: str
    decision: str
    user_id: str
    user_email: str | None = None
    reason: str | None
    decided_at: datetime
    expires_at: datetime


class IncidentSummaryDTO(BaseModel):
    id: str
    fingerprint: str
    environment: str
    pipeline: str
    kind: str
    parent_incident_id: str | None
    status: str
    version: int
    run_id: str | None
    partition: str | None
    error_signature: str | None
    occurrences: int
    llm_calls: int
    cost_usd: float
    budget_bumps_used: int
    analysis_no: int
    confirmed_cause: str | None
    top_cause: str | None = None
    top_confidence: float | None = None
    proposed_action_type: str | None = None
    opened_at: datetime
    closed_at: datetime | None


class IncidentListResponse(BaseModel):
    items: list[IncidentSummaryDTO]
    counts: dict[str, int]
    total: int


class IncidentDetailResponse(BaseModel):
    incident: IncidentSummaryDTO
    evidence: list[EvidenceDTO]
    hypotheses: list[HypothesisDTO]
    actions: list[ActionDTO]
    approvals: list[ApprovalDTO]
    playbook_guidance: str
    effective_max_calls: int
    effective_max_usd: float
    can_bump_budget: bool
    has_unresolved_submitting: bool


class AuditEventDTO(BaseModel):
    seq: int
    incident_id: str | None
    actor_type: str
    actor_id: str
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: DecisionType
    action_hash: str = Field(min_length=16, max_length=128)
    reason: str | None = Field(default=None, max_length=500)


class DecisionResponse(BaseModel):
    approval: ApprovalDTO
    action_status: str
    incident_status: str


class CloseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmed_cause: Cause
    note: str | None = Field(default=None, max_length=1000)


class BudgetBumpResponse(BaseModel):
    incident_id: str
    budget_bumps_used: int
    effective_max_calls: int
    effective_max_usd: float


def _build_incident_summary(db: Session, row: IncidentRow) -> IncidentSummaryDTO:
    top_hyp = db.scalar(
        select(HypothesisRow)
        .where(HypothesisRow.incident_id == row.id, HypothesisRow.analysis_no == row.analysis_no)
        .order_by(HypothesisRow.rank.asc())
        .limit(1)
    )
    proposed = db.scalar(
        select(ActionRow)
        .where(
            ActionRow.incident_id == row.id,
            ActionRow.analysis_no == row.analysis_no,
            ActionRow.status.in_([ActionStatus.PROPOSED.value, ActionStatus.QUEUED.value, ActionStatus.SUBMITTING.value]),
        )
        .order_by(ActionRow.created_at.desc())
        .limit(1)
    )
    return IncidentSummaryDTO(
        id=row.id,
        fingerprint=row.fingerprint,
        environment=row.environment,
        pipeline=row.pipeline,
        kind=row.kind,
        parent_incident_id=row.parent_incident_id,
        status=row.status,
        version=row.version,
        run_id=row.run_id,
        partition=row.partition,
        error_signature=row.error_signature,
        occurrences=row.occurrences,
        llm_calls=row.llm_calls,
        cost_usd=float(row.cost_usd),
        budget_bumps_used=row.budget_bumps_used,
        analysis_no=row.analysis_no,
        confirmed_cause=row.confirmed_cause,
        top_cause=top_hyp.cause if top_hyp else None,
        top_confidence=float(top_hyp.confidence) if top_hyp else None,
        proposed_action_type=proposed.type if proposed else None,
        opened_at=row.opened_at,
        closed_at=row.closed_at,
    )


@router.get("/incidents", response_model=IncidentListResponse)
def list_incidents(
    status_filter: str | None = Query(default=None, alias="status"),
    environment: str | None = None,
    pipeline: str | None = None,
    cause: str | None = None,
    q: str | None = None,
    _user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IncidentListResponse:
    all_rows = db.scalars(select(IncidentRow).order_by(IncidentRow.opened_at.desc())).all()
    counts: dict[str, int] = {}
    items: list[IncidentSummaryDTO] = []

    search = q.strip().lower() if q else ""
    for row in all_rows:
        counts[row.status] = counts.get(row.status, 0) + 1
        summary = _build_incident_summary(db, row)
        if status_filter and row.status != status_filter:
            continue
        if environment and row.environment != environment:
            continue
        if pipeline and row.pipeline != pipeline:
            continue
        if cause and summary.top_cause != cause and row.confirmed_cause != cause:
            continue
        if search:
            haystack = " ".join(
                [
                    row.id,
                    row.pipeline,
                    row.environment,
                    row.partition or "",
                    row.error_signature or "",
                    summary.top_cause or "",
                ]
            ).lower()
            if search not in haystack:
                continue
        items.append(summary)

    return IncidentListResponse(items=items, counts=counts, total=len(all_rows))


@router.get("/incidents/{incident_id}", response_model=IncidentDetailResponse)
def get_incident_detail(
    incident_id: str,
    _user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> IncidentDetailResponse:
    row = db.get(IncidentRow, incident_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy sự cố.")

    policy = load_policies(settings.policy_dir)
    summary = _build_incident_summary(db, row)

    ev_rows = db.scalars(
        select(EvidenceRow).where(EvidenceRow.incident_id == incident_id).order_by(EvidenceRow.collected_at.asc())
    ).all()
    hyp_rows = db.scalars(
        select(HypothesisRow)
        .where(HypothesisRow.incident_id == incident_id)
        .order_by(HypothesisRow.analysis_no.desc(), HypothesisRow.rank.asc())
    ).all()
    act_rows = db.scalars(
        select(ActionRow).where(ActionRow.incident_id == incident_id).order_by(ActionRow.created_at.desc())
    ).all()
    action_ids = [a.id for a in act_rows]
    appr_rows = (
        db.scalars(select(ApprovalRow).where(ApprovalRow.action_id.in_(action_ids))).all() if action_ids else []
    )
    user_map = {u.id: u.email for u in db.scalars(select(UserRow)).all()}

    guidance = "Kiểm tra bằng chứng và dòng thời gian để xác định bước xử lý an toàn."
    if summary.top_cause:
        matched_cond = act_rows[0].condition_matched if act_rows and act_rows[0].condition_matched else None
        for rule in policy.playbook.rules:
            if rule.cause.value == summary.top_cause and (
                matched_cond is None or rule.condition == matched_cond or rule.condition == "any"
            ):
                guidance = rule.guidance_vi
                break

    bumps = min(row.budget_bumps_used, policy.limits.max_budget_bumps_per_incident)
    eff_calls = policy.limits.max_llm_calls_per_incident + bumps * policy.limits.budget_bump_calls
    eff_usd = round(policy.limits.max_usd_per_incident + bumps * policy.limits.budget_bump_usd, 6)
    target_key = compute_target_key(row.environment, row.pipeline, row.partition)

    return IncidentDetailResponse(
        incident=summary,
        evidence=[
            EvidenceDTO(
                id=e.id,
                incident_id=e.incident_id,
                kind=e.kind,
                source_ref=e.source_ref,
                content=e.content,
                content_sha256=e.content_sha256,
                truncated=e.truncated,
                collected_at=e.collected_at,
            )
            for e in ev_rows
        ],
        hypotheses=[
            HypothesisDTO(
                id=h.id,
                analysis_no=h.analysis_no,
                rank=h.rank,
                cause=h.cause,
                summary=h.summary,
                citations=[CitationDTO(evidence_id=c["evidence_id"], quote=c["quote"]) for c in (h.citations_json or [])],
                confidence=float(h.confidence),
                missing_evidence=h.missing_evidence,
                model=h.model,
                prompt_version=h.prompt_version,
            )
            for h in hyp_rows
        ],
        actions=[
            ActionDTO(
                id=a.id,
                incident_id=a.incident_id,
                hypothesis_id=a.hypothesis_id,
                analysis_no=a.analysis_no,
                type=a.type,
                environment=a.environment,
                pipeline=a.pipeline,
                params=dict(a.params_json or {}),
                parent_run_id=a.parent_run_id,
                code_version=a.code_version,
                policy_version=a.policy_version,
                action_hash=a.action_hash,
                status=a.status,
                external_ref=a.external_ref,
                condition_matched=a.condition_matched,
                created_at=a.created_at,
                updated_at=a.updated_at,
            )
            for a in act_rows
        ],
        approvals=[
            ApprovalDTO(
                id=ap.id,
                action_id=ap.action_id,
                action_hash=ap.action_hash,
                decision=ap.decision,
                user_id=ap.user_id,
                user_email=user_map.get(ap.user_id),
                reason=ap.reason,
                decided_at=ap.decided_at,
                expires_at=ap.expires_at,
            )
            for ap in appr_rows
        ],
        playbook_guidance=guidance,
        effective_max_calls=eff_calls,
        effective_max_usd=eff_usd,
        can_bump_budget=row.budget_bumps_used < policy.limits.max_budget_bumps_per_incident,
        has_unresolved_submitting=has_unresolved_submitting_on_target(db, target_key),
    )


@router.get("/incidents/{incident_id}/timeline", response_model=list[AuditEventDTO])
def get_incident_timeline(
    incident_id: str,
    _user: UserRow = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AuditEventDTO]:
    if db.get(IncidentRow, incident_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy sự cố.")
    events = db.scalars(
        select(AuditEventRow).where(AuditEventRow.incident_id == incident_id).order_by(AuditEventRow.seq.asc())
    ).all()
    return [
        AuditEventDTO(
            seq=e.seq,
            incident_id=e.incident_id,
            actor_type=e.actor_type,
            actor_id=e.actor_id,
            event_type=e.event_type,
            payload=dict(e.payload_json or {}),
            created_at=e.created_at,
        )
        for e in events
    ]


@router.post("/actions/{action_id}/decision", response_model=DecisionResponse)
def decide_action(
    action_id: str,
    payload: DecisionRequest,
    request: Request,
    user: UserRow = Depends(require_on_call),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> DecisionResponse:
    rate_limiter.check(f"decision:{user.id}", limit=settings.decision_rate_limit_per_minute)
    policy = load_policies(settings.policy_dir)

    action = db.get(ActionRow, action_id)
    if action is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy hành động.")
    incident = db.get(IncidentRow, action.incident_id)
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy sự cố.")

    if action.analysis_no != incident.analysis_no or action.status != ActionStatus.PROPOSED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Hành động đã thay đổi hoặc đã được xử lý. Vui lòng tải lại để xem mới nhất.",
        )

    recomputed = compute_action_hash(
        action_id=action.id,
        incident_id=action.incident_id,
        analysis_no=action.analysis_no,
        action_type=action.type,
        environment=action.environment,
        pipeline=action.pipeline,
        params=dict(action.params_json or {}),
        parent_run_id=action.parent_run_id,
        code_version=action.code_version,
        policy_version=action.policy_version,
    )
    if payload.action_hash != action.action_hash or payload.action_hash != recomputed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="action_hash không khớp với bản mới nhất. Vui lòng xem lại hành động trước khi duyệt.",
        )

    if IncidentStatus(incident.status) != IncidentStatus.AWAITING_APPROVAL:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Sự cố đang ở trạng thái {incident.status}, không thể duyệt.",
        )

    # Atomic single-winner concurrency via unique(approvals.action_id)
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=policy.limits.approval_ttl_minutes)
    approval = ApprovalRow(
        id=f"appr-{uuid.uuid4().hex[:10]}",
        action_id=action.id,
        action_hash=recomputed,
        decision=payload.decision.value,
        user_id=user.id,
        reason=payload.reason,
        decided_at=now,
        expires_at=expires_at,
    )
    db.add(approval)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Hành động này đã có người duyệt/từ chối trước đó.",
        ) from exc

    if payload.decision == DecisionType.APPROVE:
        action.status = ActionStatus.QUEUED.value
        action.updated_at = now
        target_status = IncidentStatus.EXECUTING
        event_type = "action.approved"
        enqueue_job(db, incident_id=incident.id, kind=JobKind.EXECUTE, payload={"action_id": action.id})
    else:
        action.status = ActionStatus.CANCELLED.value
        action.updated_at = now
        release_action_targets(db, action.id)
        target_status = IncidentStatus.NEEDS_HUMAN
        event_type = "action.rejected"

    transition_incident(
        db,
        incident,
        target_status,
        actor_type=ActorType.USER,
        actor_id=user.id,
        event_type=event_type,
        payload={
            "action_id": action.id,
            "action_hash": recomputed,
            "decision": payload.decision.value,
            "reason": payload.reason,
            "approver_email": user.email,
        },
    )
    db.commit()

    return DecisionResponse(
        approval=ApprovalDTO(
            id=approval.id,
            action_id=approval.action_id,
            action_hash=approval.action_hash,
            decision=approval.decision,
            user_id=approval.user_id,
            user_email=user.email,
            reason=approval.reason,
            decided_at=approval.decided_at,
            expires_at=approval.expires_at,
        ),
        action_status=action.status,
        incident_status=incident.status,
    )


@router.post("/incidents/{incident_id}/reanalyze", response_model=IncidentSummaryDTO)
def reanalyze_incident(
    incident_id: str,
    user: UserRow = Depends(require_on_call),
    db: Session = Depends(get_db),
) -> IncidentSummaryDTO:
    incident = db.get(IncidentRow, incident_id)
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy sự cố.")
    if IncidentStatus(incident.status) not in {IncidentStatus.NEEDS_HUMAN, IncidentStatus.AWAITING_APPROVAL}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Không thể phân tích lại từ trạng thái {incident.status}.",
        )

    # Cancel old proposed actions atomically in the same transaction;
    # keep any unresolved 'submitting' target lock untouched (Hard Rule #8).
    old_actions = db.scalars(
        select(ActionRow).where(ActionRow.incident_id == incident_id, ActionRow.status == ActionStatus.PROPOSED.value)
    ).all()
    now = datetime.now(UTC)
    for act in old_actions:
        act.status = ActionStatus.CANCELLED.value
        act.updated_at = now
        has_submitting_target = db.scalar(
            select(ActionTargetRow.id).where(ActionTargetRow.action_id == act.id, ActionTargetRow.active.is_(True))
        )
        if has_submitting_target is not None:
            release_action_targets(db, act.id)

    incident.analysis_no += 1
    enqueue_job(
        db,
        incident_id=incident.id,
        kind=JobKind.COLLECT,
        payload={"analysis_no": incident.analysis_no, "requested_by": user.id},
    )
    transition_incident(
        db,
        incident,
        IncidentStatus.COLLECTING,
        actor_type=ActorType.USER,
        actor_id=user.id,
        event_type="incident.reanalyze_requested",
        payload={"analysis_no": incident.analysis_no, "cancelled_actions": [a.id for a in old_actions]},
    )
    db.commit()
    return _build_incident_summary(db, incident)


@router.post("/incidents/{incident_id}/budget-bump", response_model=BudgetBumpResponse)
def bump_incident_budget(
    incident_id: str,
    user: UserRow = Depends(require_on_call),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> BudgetBumpResponse:
    policy = load_policies(settings.policy_dir)
    incident = db.get(IncidentRow, incident_id)
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy sự cố.")
    if incident.budget_bumps_used >= policy.limits.max_budget_bumps_per_incident:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Sự cố đã sử dụng tối đa số lần cấp thêm ngân sách (1 lần).",
        )

    incident.budget_bumps_used += 1
    eff_calls = policy.limits.max_llm_calls_per_incident + incident.budget_bumps_used * policy.limits.budget_bump_calls
    eff_usd = round(
        policy.limits.max_usd_per_incident + incident.budget_bumps_used * policy.limits.budget_bump_usd, 6
    )
    append_audit(
        db,
        incident_id=incident.id,
        actor_type=ActorType.USER,
        actor_id=user.id,
        event_type="incident.budget_bumped",
        payload={
            "budget_bumps_used": incident.budget_bumps_used,
            "effective_max_calls": eff_calls,
            "effective_max_usd": eff_usd,
        },
    )
    db.commit()
    return BudgetBumpResponse(
        incident_id=incident.id,
        budget_bumps_used=incident.budget_bumps_used,
        effective_max_calls=eff_calls,
        effective_max_usd=eff_usd,
    )


@router.post("/incidents/{incident_id}/close", response_model=IncidentSummaryDTO)
def close_incident(
    incident_id: str,
    payload: CloseRequest,
    user: UserRow = Depends(require_on_call),
    db: Session = Depends(get_db),
) -> IncidentSummaryDTO:
    incident = db.get(IncidentRow, incident_id)
    if incident is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy sự cố.")
    if IncidentStatus(incident.status) != IncidentStatus.NEEDS_HUMAN:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Chỉ đóng thủ công được từ NEEDS_HUMAN (hiện tại: {incident.status}).",
        )

    transition_incident(
        db,
        incident,
        IncidentStatus.CLOSED,
        actor_type=ActorType.USER,
        actor_id=user.id,
        event_type="incident.closed",
        confirmed_cause=payload.confirmed_cause,
        payload={"confirmed_cause": payload.confirmed_cause.value, "note": payload.note},
    )
    db.commit()
    return _build_incident_summary(db, incident)
