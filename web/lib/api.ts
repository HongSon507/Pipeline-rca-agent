import type {
  AuditEventItem,
  Cause,
  DecisionResponse,
  IncidentDetailResponse,
  IncidentListResponse,
  IncidentSummary,
  PipelineSummary,
  SystemStatus,
  UserInfo,
} from './types';

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'same-origin',
    cache: 'no-store',
    ...init,
    headers: {
      ...(init?.body ? { 'content-type': 'application/json' } : {}),
      ...init?.headers,
    },
  });

  if (!res.ok) {
    let detail = `Lỗi HTTP ${res.status}`;
    try {
      const parsed = (await res.json()) as { detail?: string };
      if (parsed.detail) detail = parsed.detail;
    } catch {
      // keep default message
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const api = {
  login: (email: string, password: string): Promise<UserInfo> =>
    requestJson<UserInfo>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),

  logout: (): Promise<{ ok: boolean }> =>
    requestJson<{ ok: boolean }>('/api/auth/logout', { method: 'POST' }),

  me: (): Promise<UserInfo> => requestJson<UserInfo>('/api/auth/me'),

  getSystemStatus: (): Promise<SystemStatus> => requestJson<SystemStatus>('/api/system/status'),

  getPipelines: (): Promise<PipelineSummary[]> => requestJson<PipelineSummary[]>('/api/pipelines'),

  getIncidents: (filters?: {
    status?: string;
    environment?: string;
    cause?: string;
    q?: string;
  }): Promise<IncidentListResponse> => {
    const params = new URLSearchParams();
    if (filters?.status) params.set('status', filters.status);
    if (filters?.environment) params.set('environment', filters.environment);
    if (filters?.cause) params.set('cause', filters.cause);
    if (filters?.q) params.set('q', filters.q);
    const qs = params.toString();
    return requestJson<IncidentListResponse>(`/api/incidents${qs ? `?${qs}` : ''}`);
  },

  getIncidentDetail: (id: string): Promise<IncidentDetailResponse> =>
    requestJson<IncidentDetailResponse>(`/api/incidents/${encodeURIComponent(id)}`),

  getIncidentTimeline: (id: string): Promise<AuditEventItem[]> =>
    requestJson<AuditEventItem[]>(`/api/incidents/${encodeURIComponent(id)}/timeline`),

  decideAction: (
    actionId: string,
    payload: { decision: 'approve' | 'reject'; action_hash: string; reason?: string }
  ): Promise<DecisionResponse> =>
    requestJson<DecisionResponse>(`/api/actions/${encodeURIComponent(actionId)}/decision`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  reanalyzeIncident: (id: string): Promise<IncidentSummary> =>
    requestJson<IncidentSummary>(`/api/incidents/${encodeURIComponent(id)}/reanalyze`, {
      method: 'POST',
    }),

  bumpBudget: (
    id: string
  ): Promise<{
    incident_id: string;
    budget_bumps_used: number;
    effective_max_calls: number;
    effective_max_usd: number;
  }> =>
    requestJson(`/api/incidents/${encodeURIComponent(id)}/budget-bump`, {
      method: 'POST',
    }),

  closeIncident: (id: string, confirmedCause: Cause, note?: string): Promise<IncidentSummary> =>
    requestJson<IncidentSummary>(`/api/incidents/${encodeURIComponent(id)}/close`, {
      method: 'POST',
      body: JSON.stringify({ confirmed_cause: confirmedCause, note }),
    }),

  setTheme: (theme: 'light dark' | 'light' | 'dark'): Promise<{ theme: string }> =>
    requestJson<{ theme: string }>('/api/theme', {
      method: 'POST',
      body: JSON.stringify({ theme }),
    }),
};
