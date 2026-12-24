import type { Cause, EvidenceKind, IncidentKind, IncidentStatus } from './types';

export const STATUS_LABELS: Record<IncidentStatus, string> = {
  COLLECTING: 'Đang thu thập',
  ANALYZING: 'Đang phân tích',
  AWAITING_APPROVAL: 'Chờ duyệt',
  EXECUTING: 'Đang thực thi',
  VERIFYING: 'Đang kiểm chứng',
  RESOLVED: 'Đã giải quyết',
  SELF_RECOVERED: 'Tự phục hồi',
  NEEDS_HUMAN: 'Cần kỹ sư',
  CLOSED: 'Đã đóng',
};

export const STATUS_TONE: Record<IncidentStatus, 'amber' | 'rose' | 'indigo' | 'emerald' | 'slate'> = {
  COLLECTING: 'indigo',
  ANALYZING: 'indigo',
  AWAITING_APPROVAL: 'amber',
  EXECUTING: 'indigo',
  VERIFYING: 'indigo',
  RESOLVED: 'emerald',
  SELF_RECOVERED: 'emerald',
  NEEDS_HUMAN: 'rose',
  CLOSED: 'slate',
};

export const KIND_LABELS: Record<IncidentKind, string> = {
  run_failed: 'Run lỗi',
  data_late: 'Dữ liệu trễ',
  check_failed: 'Check lỗi',
};

export const CAUSE_LABELS: Record<Cause, string> = {
  source_late: 'Nguồn trễ',
  source_unavailable: 'Nguồn mất kết nối',
  schema_change: 'Đổi schema',
  data_quality: 'Chất lượng dữ liệu',
  code_bug: 'Lỗi code',
  credential: 'Lỗi credential',
  resource_limit: 'Hết tài nguyên (OOM)',
  resource_contention: 'Tranh chấp khóa',
  upstream_failure: 'Thượng nguồn lỗi',
  unknown: 'Chưa xác định',
};

export const ALL_CAUSES: Cause[] = [
  'source_late',
  'source_unavailable',
  'schema_change',
  'data_quality',
  'code_bug',
  'credential',
  'resource_limit',
  'resource_contention',
  'upstream_failure',
  'unknown',
];

export const EVIDENCE_LABELS: Record<EvidenceKind, string> = {
  log: 'Log thực thi',
  source_probe: 'Thăm dò nguồn',
  schema: 'Schema diff',
  lineage: 'Lineage',
  metric: 'Metric',
  run_history: 'Lịch sử run',
  similar_incident: 'Sự cố tương tự',
};

export function formatRelativeTime(iso: string): string {
  const diffSec = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (diffSec < 60) return `${diffSec}s trước`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}p trước`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}g trước`;
  return `${Math.floor(diffHr / 24)}n trước`;
}

export function formatShortHash(hash: string): string {
  if (hash.length <= 14) return hash;
  return `${hash.slice(0, 8)}…${hash.slice(-6)}`;
}

export function formatUsd(value: number): string {
  return `$${value.toFixed(4)}`;
}

export function formatDateTime(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleString('vi-VN', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}
