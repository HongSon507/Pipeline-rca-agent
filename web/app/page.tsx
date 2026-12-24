'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Database,
  RefreshCw,
  Search,
  ShieldAlert,
  Wrench,
} from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { StatusBadge } from '@/components/StatusBadge';
import { ApiError, api } from '@/lib/api';
import { ALL_CAUSES, CAUSE_LABELS, KIND_LABELS, formatRelativeTime, formatUsd } from '@/lib/format';
import type { IncidentListResponse, PipelineSummary, UserInfo } from '@/lib/types';

export default function IncidentsHomePage() {
  const router = useRouter();
  const [user, setUser] = useState<UserInfo | null>(null);
  const [data, setData] = useState<IncidentListResponse | null>(null);
  const [pipelines, setPipelines] = useState<PipelineSummary[]>([]);
  const [statusFilter, setStatusFilter] = useState('');
  const [envFilter, setEnvFilter] = useState('');
  const [causeFilter, setCauseFilter] = useState('');
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(true);

  const loadAll = useCallback(async () => {
    try {
      const [incRes, pipRes] = await Promise.all([
        api.getIncidents({
          status: statusFilter || undefined,
          environment: envFilter || undefined,
          cause: causeFilter || undefined,
          q: searchQuery || undefined,
        }),
        api.getPipelines(),
      ]);
      setData(incRes);
      setPipelines(pipRes);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace('/login');
      }
    } finally {
      setLoading(false);
    }
  }, [statusFilter, envFilter, causeFilter, searchQuery, router]);

  useEffect(() => {
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => router.replace('/login'));
  }, [router]);

  useEffect(() => {
    if (!user) return;
    void loadAll();
    const timer = window.setInterval(() => {
      void loadAll();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [user, loadAll]);

  if (!user) {
    return (
      <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', color: 'var(--ink-secondary)' }}>
        Đang kiểm tra phiên đăng nhập...
      </div>
    );
  }

  const counts = data?.counts ?? {};
  const awaitingCount = counts.AWAITING_APPROVAL ?? 0;
  const needsHumanCount = counts.NEEDS_HUMAN ?? 0;
  const activeCount = (counts.COLLECTING ?? 0) + (counts.ANALYZING ?? 0) + (counts.EXECUTING ?? 0) + (counts.VERIFYING ?? 0);
  const resolvedCount = (counts.RESOLVED ?? 0) + (counts.SELF_RECOVERED ?? 0) + (counts.CLOSED ?? 0);

  return (
    <AppShell user={user} title="Trung tâm điều phối sự cố">
      {/* Compact Pipeline Health Strip */}
      {pipelines.length > 0 && (
        <section className="pipeline-strip" aria-label="Tóm tắt tình trạng pipeline">
          {pipelines.map((p) => {
            const tone = p.freshness_status === 'healthy' ? 'emerald' : p.freshness_status === 'warning' ? 'amber' : 'rose';
            return (
              <Link
                key={`${p.environment}-${p.pipeline}`}
                href="/pipelines"
                className="pipeline-chip"
              >
                <div style={{ minWidth: 0 }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    <Database size={14} style={{ color: 'var(--ink-muted)', flex: 'none' }} aria-hidden="true" />
                    <strong className="mono" style={{ fontSize: 12.5, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                      {p.pipeline}
                    </strong>
                  </div>
                  <div style={{ fontSize: 11.5, color: 'var(--ink-secondary)', marginTop: 2 }}>
                    {p.environment} · {p.open_incidents_count} sự cố mở
                  </div>
                </div>
                <span className={`badge badge-${tone}`}>{p.freshness_status}</span>
              </Link>
            );
          })}
        </section>
      )}

      {/* 4 Clickable KPI Summary Cards */}
      <section className="kpi-grid" aria-label="Thống kê sự cố">
        <button
          type="button"
          className={`kpi-card ${statusFilter === 'AWAITING_APPROVAL' ? 'active' : ''}`}
          onClick={() => setStatusFilter(statusFilter === 'AWAITING_APPROVAL' ? '' : 'AWAITING_APPROVAL')}
        >
          <div className="kpi-label">
            <span>Chờ duyệt HITL</span>
            <ShieldAlert size={16} style={{ color: 'var(--amber)' }} aria-hidden="true" />
          </div>
          <div className="kpi-value" style={{ color: awaitingCount > 0 ? 'var(--amber)' : 'var(--ink)' }}>
            {awaitingCount}
          </div>
        </button>

        <button
          type="button"
          className={`kpi-card ${statusFilter === 'NEEDS_HUMAN' ? 'active' : ''}`}
          onClick={() => setStatusFilter(statusFilter === 'NEEDS_HUMAN' ? '' : 'NEEDS_HUMAN')}
        >
          <div className="kpi-label">
            <span>Cần kỹ sư xử lý</span>
            <AlertTriangle size={16} style={{ color: 'var(--rose)' }} aria-hidden="true" />
          </div>
          <div className="kpi-value" style={{ color: needsHumanCount > 0 ? 'var(--rose)' : 'var(--ink)' }}>
            {needsHumanCount}
          </div>
        </button>

        <button
          type="button"
          className={`kpi-card ${statusFilter === 'EXECUTING' ? 'active' : ''}`}
          onClick={() => setStatusFilter(statusFilter === 'EXECUTING' ? '' : 'EXECUTING')}
        >
          <div className="kpi-label">
            <span>Đang phân tích / chạy</span>
            <Wrench size={16} style={{ color: 'var(--indigo)' }} aria-hidden="true" />
          </div>
          <div className="kpi-value">{activeCount}</div>
        </button>

        <button
          type="button"
          className={`kpi-card ${statusFilter === 'RESOLVED' ? 'active' : ''}`}
          onClick={() => setStatusFilter(statusFilter === 'RESOLVED' ? '' : 'RESOLVED')}
        >
          <div className="kpi-label">
            <span>Đã xử lý / đóng</span>
            <CheckCircle2 size={16} style={{ color: 'var(--emerald)' }} aria-hidden="true" />
          </div>
          <div className="kpi-value" style={{ color: 'var(--emerald)' }}>{resolvedCount}</div>
        </button>
      </section>

      {/* Main Incident Feed Card */}
      <section className="card">
        <div className="filter-bar">
          <div style={{ position: 'relative', flex: '1 1 220px', minWidth: 180 }}>
            <Search
              size={14}
              aria-hidden="true"
              style={{ position: 'absolute', left: 10, top: '50%', transform: 'translateY(-50%)', color: 'var(--ink-muted)' }}
            />
            <input
              type="search"
              className="input"
              style={{ width: '100%', paddingLeft: 32 }}
              placeholder="Tìm pipeline, partition, chữ ký lỗi..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>

          <select
            className="select"
            aria-label="Lọc theo trạng thái"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">Tất cả trạng thái</option>
            <option value="AWAITING_APPROVAL">Chờ duyệt</option>
            <option value="NEEDS_HUMAN">Cần kỹ sư</option>
            <option value="COLLECTING">Đang thu thập</option>
            <option value="ANALYZING">Đang phân tích</option>
            <option value="EXECUTING">Đang thực thi</option>
            <option value="VERIFYING">Đang kiểm chứng</option>
            <option value="RESOLVED">Đã giải quyết</option>
            <option value="CLOSED">Đã đóng</option>
          </select>

          <select
            className="select"
            aria-label="Lọc theo môi trường"
            value={envFilter}
            onChange={(e) => setEnvFilter(e.target.value)}
          >
            <option value="">Mọi môi trường</option>
            <option value="sandbox">sandbox</option>
            <option value="staging">staging</option>
          </select>

          <select
            className="select"
            aria-label="Lọc theo nguyên nhân"
            value={causeFilter}
            onChange={(e) => setCauseFilter(e.target.value)}
          >
            <option value="">Mọi nguyên nhân</option>
            {ALL_CAUSES.map((c) => (
              <option key={c} value={c}>
                {CAUSE_LABELS[c]}
              </option>
            ))}
          </select>

          <button type="button" className="btn btn-sm" onClick={() => void loadAll()} title="Làm mới ngay">
            <RefreshCw size={13} aria-hidden="true" />
            <span>Tự làm mới 5s</span>
          </button>
        </div>

        <div className="table-wrapper" role="region" tabIndex={0} aria-label="Danh sách sự cố pipeline">
          <table className="data-table">
            <thead>
              <tr>
                <th>Trạng thái</th>
                <th>Pipeline &amp; Phạm vi</th>
                <th>Loại / Tín hiệu</th>
                <th>Nguyên nhân Top-1</th>
                <th>Đề xuất</th>
                <th>Chi phí LLM</th>
                <th>Mở lúc</th>
                <th aria-label="Hành động" />
              </tr>
            </thead>
            <tbody>
              {loading && !data ? (
                <tr>
                  <td colSpan={8} style={{ textAlign: 'center', padding: 36, color: 'var(--ink-secondary)' }}>
                    Đang tải danh sách sự cố...
                  </td>
                </tr>
              ) : !data || data.items.length === 0 ? (
                <tr>
                  <td colSpan={8} style={{ textAlign: 'center', padding: 36, color: 'var(--ink-secondary)' }}>
                    Không có sự cố nào khớp bộ lọc hiện tại.
                  </td>
                </tr>
              ) : (
                data.items.map((inc) => {
                  const displayCause = inc.confirmed_cause ?? inc.top_cause;
                  return (
                    <tr key={inc.id}>
                      <td data-label="Trạng thái">
                        <StatusBadge status={inc.status} />
                      </td>
                      <td data-label="Pipeline">
                        <Link href={`/incidents/${inc.id}`} style={{ display: 'block' }}>
                          <div className="mono" style={{ fontWeight: 600, color: 'var(--accent)' }}>
                            {inc.pipeline}
                          </div>
                          <div style={{ fontSize: 12, color: 'var(--ink-secondary)' }}>
                            {inc.environment} · <span className="mono">{inc.partition ?? 'unpartitioned'}</span>
                          </div>
                        </Link>
                      </td>
                      <td data-label="Loại">
                        <span className="badge badge-slate" style={{ fontSize: 11 }}>
                          {KIND_LABELS[inc.kind]}
                        </span>
                        {inc.error_signature && (
                          <div
                            className="mono"
                            style={{
                              fontSize: 11.5,
                              color: 'var(--ink-muted)',
                              maxWidth: 220,
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                              marginTop: 3,
                            }}
                            title={inc.error_signature}
                          >
                            {inc.error_signature}
                          </div>
                        )}
                      </td>
                      <td data-label="Nguyên nhân">
                        {displayCause ? (
                          <div>
                            <div style={{ fontWeight: 500 }}>{CAUSE_LABELS[displayCause]}</div>
                            {inc.top_confidence !== null && (
                              <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 3 }}>
                                <div className="meter" style={{ width: 64 }}>
                                  <div
                                    style={{
                                      width: `${Math.round(inc.top_confidence * 100)}%`,
                                      background: 'var(--accent)',
                                    }}
                                  />
                                </div>
                                <span className="mono" style={{ fontSize: 11, color: 'var(--ink-muted)' }}>
                                  {Math.round(inc.top_confidence * 100)}%
                                </span>
                              </div>
                            )}
                          </div>
                        ) : (
                          <span style={{ color: 'var(--ink-muted)' }}>—</span>
                        )}
                      </td>
                      <td data-label="Đề xuất">
                        {inc.proposed_action_type ? (
                          <span className={`badge ${inc.proposed_action_type === 'retry' ? 'badge-indigo' : 'badge-amber'}`}>
                            {inc.proposed_action_type.toUpperCase()}
                          </span>
                        ) : (
                          <span className="badge badge-slate" style={{ fontSize: 11 }}>Thủ công</span>
                        )}
                      </td>
                      <td data-label="Chi phí LLM" className="mono" style={{ fontSize: 12 }}>
                        {inc.llm_calls}/4 · {formatUsd(inc.cost_usd)}
                      </td>
                      <td data-label="Mở lúc" style={{ fontSize: 12, color: 'var(--ink-secondary)', whiteSpace: 'nowrap' }}>
                        {formatRelativeTime(inc.opened_at)}
                      </td>
                      <td data-label="Chi tiết" style={{ textAlign: 'right' }}>
                        <Link href={`/incidents/${inc.id}`} className="btn btn-sm">
                          Mở
                          <ArrowRight size={13} aria-hidden="true" />
                        </Link>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>
    </AppShell>
  );
}
