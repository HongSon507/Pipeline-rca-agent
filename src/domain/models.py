"""Immutable Pydantic v2 domain models matching docs/SPEC.md Section 2."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class IncidentKind(StrEnum):
    RUN_FAILED = "run_failed"
    DATA_LATE = "data_late"
    CHECK_FAILED = "check_failed"


class IncidentStatus(StrEnum):
    COLLECTING = "COLLECTING"
    ANALYZING = "ANALYZING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    EXECUTING = "EXECUTING"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    SELF_RECOVERED = "SELF_RECOVERED"
    NEEDS_HUMAN = "NEEDS_HUMAN"
    CLOSED = "CLOSED"


class EvidenceKind(StrEnum):
    LOG = "log"
    METRIC = "metric"
    LINEAGE = "lineage"
    SCHEMA = "schema"
    RUN_HISTORY = "run_history"
    SOURCE_PROBE = "source_probe"
    SIMILAR_INCIDENT = "similar_incident"


class Cause(StrEnum):
    SOURCE_LATE = "source_late"
    SOURCE_UNAVAILABLE = "source_unavailable"
    SCHEMA_CHANGE = "schema_change"
    DATA_QUALITY = "data_quality"
    CODE_BUG = "code_bug"
    CREDENTIAL = "credential"
    RESOURCE_LIMIT = "resource_limit"
    RESOURCE_CONTENTION = "resource_contention"
    UPSTREAM_FAILURE = "upstream_failure"
    UNKNOWN = "unknown"


class ActionType(StrEnum):
    RETRY = "retry"
    BACKFILL = "backfill"


class ActionStatus(StrEnum):
    PROPOSED = "proposed"
    QUEUED = "queued"
    SUBMITTING = "submitting"
    SUBMITTED = "submitted"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_ACTION_STATUSES: frozenset[ActionStatus] = frozenset(
    {ActionStatus.QUEUED, ActionStatus.SUBMITTING, ActionStatus.SUBMITTED}
)


class DecisionType(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class ActorType(StrEnum):
    USER = "user"
    SYSTEM = "system"
    AGENT = "agent"


class UserRole(StrEnum):
    ON_CALL = "on_call"
    VIEWER = "viewer"


class JobKind(StrEnum):
    COLLECT = "collect"
    ANALYZE = "analyze"
    EXECUTE = "execute"
    VERIFY = "verify"


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class FreshnessStatus(StrEnum):
    HEALTHY = "healthy"
    WARNING = "warning"
    DEGRADED = "degraded"
    UNKNOWN = "unknown"


class Citation(FrozenModel):
    evidence_id: str
    quote: str = Field(min_length=1)


class Incident(FrozenModel):
    id: str
    fingerprint: str
    environment: str
    pipeline: str
    kind: IncidentKind
    parent_incident_id: str | None = None
    status: IncidentStatus
    version: int = Field(ge=1)
    run_id: str | None = None
    partition: str | None = None
    error_signature: str | None = None
    occurrences: int = Field(default=1, ge=1)
    llm_calls: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    budget_bumps_used: int = Field(default=0, ge=0)
    analysis_no: int = Field(default=1, ge=1)
    confirmed_cause: Cause | None = None
    opened_at: datetime
    closed_at: datetime | None = None


class Evidence(FrozenModel):
    id: str
    incident_id: str
    kind: EvidenceKind
    source_ref: str
    content: str
    content_sha256: str
    truncated: bool = False
    collected_at: datetime


class Hypothesis(FrozenModel):
    id: str
    incident_id: str
    analysis_no: int = Field(ge=1)
    rank: int = Field(ge=1, le=3)
    cause: Cause
    summary: str
    citations: tuple[Citation, ...] = ()
    confidence: float = Field(ge=0.0, le=1.0)
    missing_evidence: str = ""
    model: str
    prompt_version: str


class Action(FrozenModel):
    id: str
    incident_id: str
    hypothesis_id: str | None = None
    analysis_no: int = Field(ge=1)
    type: ActionType
    environment: str
    pipeline: str
    params: dict[str, Any]
    parent_run_id: str | None = None
    code_version: str | None = None
    policy_version: str
    action_hash: str
    status: ActionStatus
    external_ref: str | None = None
    condition_matched: str | None = None


class ActionTarget(FrozenModel):
    action_id: str
    target_key: str
    active: bool


class Approval(FrozenModel):
    id: str
    action_id: str
    action_hash: str
    decision: DecisionType
    user_id: str
    reason: str | None = None
    decided_at: datetime
    expires_at: datetime


class User(FrozenModel):
    id: str
    email: str
    full_name: str
    role: UserRole
    is_active: bool = True


class Session(FrozenModel):
    id: str
    user_id: str
    token_hash: str
    expires_at: datetime
    created_at: datetime


class Job(FrozenModel):
    id: str
    incident_id: str
    kind: JobKind
    status: JobStatus
    payload: dict[str, Any] = Field(default_factory=dict)
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    attempts: int = Field(default=0, ge=0)
    last_error: str | None = None
    created_at: datetime
    updated_at: datetime


class WorkerState(FrozenModel):
    worker_id: str
    heartbeat_at: datetime
    poll_cursor: dict[str, Any] = Field(default_factory=dict)
    status: str = "healthy"


class PipelineSnapshot(FrozenModel):
    environment: str
    pipeline: str
    target_asset: str
    last_run_id: str | None = None
    last_run_status: str | None = None
    last_materialized_at: datetime | None = None
    freshness_status: FreshnessStatus = FreshnessStatus.UNKNOWN
    open_incidents_count: int = Field(default=0, ge=0)
    updated_at: datetime


class SystemAlert(FrozenModel):
    id: str
    source: str
    severity: str
    message: str
    active: bool = True
    created_at: datetime
    resolved_at: datetime | None = None


class AuditEvent(FrozenModel):
    seq: int
    incident_id: str | None = None
    actor_type: ActorType
    actor_id: str
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


# Policy models


class EnvironmentRule(FrozenModel):
    dagster_url: str
    code_location: str
    pipelines: tuple[str, ...]
    jobs: tuple[str, ...]
    assets: tuple[str, ...]
    max_partitions: int = Field(ge=1, le=31)


class EnvironmentsPolicy(FrozenModel):
    policy_version: str
    environments: dict[str, EnvironmentRule]


class LimitsPolicy(FrozenModel):
    policy_version: str
    max_llm_calls_per_incident: int = Field(ge=1, le=20)
    max_usd_per_incident: float = Field(gt=0.0, le=5.0)
    max_usd_per_day: float = Field(gt=0.0, le=100.0)
    max_actions_per_incident: int = Field(ge=1, le=5)
    max_budget_bumps_per_incident: int = Field(ge=0, le=2)
    budget_bump_calls: int = Field(ge=0, le=10)
    budget_bump_usd: float = Field(ge=0.0, le=2.0)
    approval_ttl_minutes: int = Field(ge=1, le=120)
    verify_timeout_minutes: int = Field(ge=1, le=60)
    llm_timeout_seconds: int = Field(ge=1, le=120)
    llm_temperature: float = Field(ge=0.0, le=0.0)
    llm_max_tokens: int = Field(ge=64, le=8000)
    send_redacted_logs_to_openai: bool


class PlaybookRule(FrozenModel):
    cause: Cause
    condition: str = Field(min_length=1)
    action_type: ActionType | None = None
    strategy: str | None = None
    forbidden_retry: bool
    guidance_vi: str


class PlaybookPolicy(FrozenModel):
    policy_version: str
    rules: tuple[PlaybookRule, ...]


class ExpectationRule(FrozenModel):
    environment: str
    pipeline: str
    target_asset: str
    upstream_assets: tuple[str, ...] = ()
    cadence: str
    expected_by_utc_hour: int = Field(ge=0, le=23)
    max_freshness_lag_minutes: int = Field(ge=1)


class ExpectationsPolicy(FrozenModel):
    policy_version: str
    expectations: tuple[ExpectationRule, ...]


class PolicyBundle(FrozenModel):
    environments: EnvironmentsPolicy
    limits: LimitsPolicy
    playbook: PlaybookPolicy
    expectations: ExpectationsPolicy
