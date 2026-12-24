export type UserRole = 'on_call' | 'viewer';

export type IncidentStatus =
  | 'COLLECTING'
  | 'ANALYZING'
  | 'AWAITING_APPROVAL'
  | 'EXECUTING'
  | 'VERIFYING'
  | 'RESOLVED'
  | 'SELF_RECOVERED'
  | 'NEEDS_HUMAN'
  | 'CLOSED';

export type IncidentKind = 'run_failed' | 'data_late' | 'check_failed';

export type EvidenceKind =
  | 'log'
  | 'metric'
  | 'lineage'
  | 'schema'
  | 'run_history'
  | 'source_probe'
  | 'similar_incident';

export type Cause =
  | 'source_late'
  | 'source_unavailable'
  | 'schema_change'
  | 'data_quality'
  | 'code_bug'
  | 'credential'
  | 'resource_limit'
  | 'resource_contention'
  | 'upstream_failure'
  | 'unknown';

export interface UserInfo {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
}

export interface Citation {
  evidence_id: string;
  quote: string;
}

export interface Evidence {
  id: string;
  incident_id: string;
  kind: EvidenceKind;
  source_ref: string;
  content: string;
  content_sha256: string;
  truncated: boolean;
  collected_at: string;
}

export interface Hypothesis {
  id: string;
  analysis_no: number;
  rank: number;
  cause: Cause;
  summary: string;
  citations: Citation[];
  confidence: number;
  missing_evidence: string;
  model: string;
  prompt_version: string;
}

export interface ActionItem {
  id: string;
  incident_id: string;
  hypothesis_id: string | null;
  analysis_no: number;
  type: 'retry' | 'backfill';
  environment: string;
  pipeline: string;
  params: Record<string, unknown>;
  parent_run_id: string | null;
  code_version: string | null;
  policy_version: string;
  action_hash: string;
  status: 'proposed' | 'queued' | 'submitting' | 'submitted' | 'succeeded' | 'failed' | 'cancelled';
  external_ref: string | null;
  condition_matched: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApprovalItem {
  id: string;
  action_id: string;
  action_hash: string;
  decision: 'approve' | 'reject';
  user_id: string;
  user_email: string | null;
  reason: string | null;
  decided_at: string;
  expires_at: string;
}

export interface IncidentSummary {
  id: string;
  fingerprint: string;
  environment: string;
  pipeline: string;
  kind: IncidentKind;
  parent_incident_id: string | null;
  status: IncidentStatus;
  version: number;
  run_id: string | null;
  partition: string | null;
  error_signature: string | null;
  occurrences: number;
  llm_calls: number;
  cost_usd: number;
  budget_bumps_used: number;
  analysis_no: number;
  confirmed_cause: Cause | null;
  top_cause: Cause | null;
  top_confidence: number | null;
  proposed_action_type: 'retry' | 'backfill' | null;
  opened_at: string;
  closed_at: string | null;
}

export interface IncidentListResponse {
  items: IncidentSummary[];
  counts: Record<string, number>;
  total: number;
}

export interface IncidentDetailResponse {
  incident: IncidentSummary;
  evidence: Evidence[];
  hypotheses: Hypothesis[];
  actions: ActionItem[];
  approvals: ApprovalItem[];
  playbook_guidance: string;
  effective_max_calls: number;
  effective_max_usd: number;
  can_bump_budget: boolean;
  has_unresolved_submitting: boolean;
}

export interface AuditEventItem {
  seq: number;
  incident_id: string | null;
  actor_type: 'user' | 'system' | 'agent';
  actor_id: string;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface PipelineSummary {
  environment: string;
  pipeline: string;
  target_asset: string;
  last_run_id: string | null;
  last_run_status: string | null;
  last_materialized_at: string | null;
  freshness_status: 'healthy' | 'warning' | 'degraded' | 'unknown';
  open_incidents_count: number;
  updated_at: string;
}

export interface WorkerHeartbeat {
  worker_id: string;
  heartbeat_at: string;
  age_seconds: number;
  status: 'healthy' | 'stale' | 'offline';
}

export interface SystemAlert {
  id: string;
  source: string;
  severity: string;
  message: string;
  active: boolean;
  created_at: string;
}

export interface SystemStatus {
  workers: WorkerHeartbeat[];
  worker_healthy: boolean;
  alerts: SystemAlert[];
  daily_llm_cost_usd: number;
  daily_llm_budget_usd: number;
  policy_version: string;
  actions_enabled: boolean;
}

export interface DecisionResponse {
  approval: ApprovalItem;
  action_status: string;
  incident_status: string;
}
