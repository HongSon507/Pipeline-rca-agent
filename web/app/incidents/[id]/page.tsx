'use client';

import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { KeyboardEvent, useCallback, useEffect, useState } from 'react';
import {
  ArrowLeft,
  Clock,
  FileText,
  GitBranch,
  History,
  PlusCircle,
  Quote,
  Sparkles,
} from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { ApprovalPanel } from '@/components/ApprovalPanel';
import { LineageDag } from '@/components/LineageDag';
import { LogEvidenceViewer } from '@/components/LogEvidenceViewer';
import { SchemaDiffView } from '@/components/SchemaDiffView';
import { StatusBadge } from '@/components/StatusBadge';
import { ApiError, api } from '@/lib/api';
import {
  CAUSE_LABELS,
  EVIDENCE_LABELS,
  KIND_LABELS,
  formatDateTime,
  formatShortHash,
  formatUsd,
} from '@/lib/format';
import type { AuditEventItem, IncidentDetailResponse, UserInfo } from '@/lib/types';

type TabKey = 'rca' | 'evidence' | 'lineage' | 'timeline';

const TABS: { key: TabKey; label: string; icon: typeof Sparkles }[] = [
  { key: 'rca', label: 'Phân tích RCA', icon: Sparkles },
  { key: 'evidence', label: 'Bằng chứng & Log', icon: FileText },
  { key: 'lineage', label: 'Lineage & Schema', icon: GitBranch },
  { key: 'timeline', label: 'Dòng thời gian Audit', icon: History },
];

export default function IncidentDetailPage() {
  const params = useParams<{ id: string }>();
  const incidentId = params.id;
  const router = useRouter();

  const [user, setUser] = useState<UserInfo | null>(null);
  const [detail, setDetail] = useState<IncidentDetailResponse | null>(null);
  const [timeline, setTimeline] = useState<AuditEventItem[]>([]);
  const [activeTab, setActiveTab] = useState<TabKey>('rca');
  const [selectedEvidenceId, setSelectedEvidenceId] = useState<string | null>(null);
  const [highlightQuote, setHighlightQuote] = useState<string | null>(null);
  const [actorFilter, setActorFilter] = useState<string>('');
  const [bumping, setBumping] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [det, tl] = await Promise.all([
        api.getIncidentDetail(incidentId),
        api.getIncidentTimeline(incidentId),
      ]);
      setDetail(det);
      setTimeline(tl);
      setSelectedEvidenceId((prev) => prev ?? det.evidence[0]?.id ?? null);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.replace('/login');
      }
    }
  }, [incidentId, router]);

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

  function jumpToCitation(evidenceId: string, quote: string) {
    setSelectedEvidenceId(evidenceId);
    setHighlightQuote(quote);
    setActiveTab('evidence');
  }

  function handleTabKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const idx = TABS.findIndex((t) => t.key === activeTab);
    if (e.key === 'ArrowRight') {
      e.preventDefault();
      setActiveTab(TABS[(idx + 1) % TABS.length].key);
    } else if (e.key === 'ArrowLeft') {
      e.preventDefault();
      setActiveTab(TABS[(idx - 1 + TABS.length) % TABS.length].key);
    }
  }

  async function handleBudgetBump() {
    setBumping(true);
    try {
      await api.bumpBudget(incidentId);
      await loadAll();
    } finally {
      setBumping(false);
    }
  }

  if (!user || !detail) {
    return (
      <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', color: 'var(--ink-secondary)' }}>
        Đang tải chi tiết sự cố...
      </div>
    );
  }

  const { incident, evidence, hypotheses, effective_max_calls, effective_max_usd, can_bump_budget } = detail;
  const callPct = Math.min(100, (incident.llm_calls / Math.max(1, effective_max_calls)) * 100);
  const filteredTimeline = actorFilter ? timeline.filter((t) => t.actor_type === actorFilter) : timeline;
  const evById = new Map(evidence.map((e) => [e.id, e]));

  return (
    <AppShell user={user} title={`Sự cố ${incident.id}`}>
      {/* Header Bar */}
      <div style={{ marginBottom: 18 }}>
        <Link href="/" style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13, color: 'var(--ink-secondary)', marginBottom: 10 }}>
          <ArrowLeft size={14} aria-hidden="true" />
          Quay lại danh sách sự cố
        </Link>

        <div className="card card-pad" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 16 }}>
          <div style={{ minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <h1 className="mono" style={{ margin: 0, fontSize: 18 }}>
                {incident.pipeline}
              </h1>
              <StatusBadge status={incident.status} />
              <span className="badge badge-slate">{KIND_LABELS[incident.kind]}</span>
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14, marginTop: 8, fontSize: 12.5, color: 'var(--ink-secondary)' }}>
              <span>Môi trường: <strong className="mono">{incident.environment}</strong></span>
              <span>Partition: <strong className="mono">{incident.partition ?? 'unpartitioned'}</strong></span>
              <span>Lần lặp: <strong className="tabular">{incident.occurrences}</strong></span>
              <span>Phân tích: <strong className="mono">#{incident.analysis_no}</strong></span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <Clock size={12} aria-hidden="true" />
                {formatDateTime(incident.opened_at)}
              </span>
            </div>
          </div>

          <div style={{ minWidth: 220 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 5 }}>
              <span style={{ color: 'var(--ink-secondary)' }}>Ngân sách LLM</span>
              <span className="mono">
                {incident.llm_calls}/{effective_max_calls} · {formatUsd(incident.cost_usd)}/${effective_max_usd.toFixed(2)}
              </span>
            </div>
            <div className="meter">
              <div
                style={{
                  width: `${callPct}%`,
                  background: callPct >= 100 ? 'var(--rose)' : callPct >= 75 ? 'var(--amber)' : 'var(--accent)',
                }}
              />
            </div>
            {user.role === 'on_call' && can_bump_budget && incident.llm_calls >= 4 && (
              <button
                type="button"
                className="btn btn-sm"
                style={{ marginTop: 8, width: '100%' }}
                disabled={bumping}
                onClick={() => void handleBudgetBump()}
                data-testid="budget-bump-btn"
              >
                <PlusCircle size={13} aria-hidden="true" />
                Cấp thêm ngân sách (1 lần)
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Main Split Workspace */}
      <div className="detail-grid">
        <section style={{ minWidth: 0 }}>
          {/* Accessible Tablist */}
          <div className="tablist" role="tablist" aria-label="Các góc nhìn điều tra sự cố" onKeyDown={handleTabKeyDown}>
            {TABS.map((tab) => {
              const Icon = tab.icon;
              const selected = activeTab === tab.key;
              return (
                <button
                  key={tab.key}
                  type="button"
                  role="tab"
                  aria-selected={selected}
                  className="tab-btn"
                  onClick={() => setActiveTab(tab.key)}
                  data-testid={`tab-${tab.key}`}
                >
                  <Icon size={14} aria-hidden="true" />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>

          {/* Tab Panel: RCA Hypotheses */}
          {activeTab === 'rca' && (
            <div role="tabpanel" aria-label="Phân tích RCA" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              {hypotheses.length === 0 ? (
                <div className="card card-pad" style={{ color: 'var(--ink-secondary)' }}>
                  Chưa có giả thuyết RCA nào cho sự cố này.
                </div>
              ) : (
                hypotheses.map((h) => (
                  <article key={h.id} className="card card-pad">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, marginBottom: 10, flexWrap: 'wrap' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        <span className="badge badge-indigo mono">#{h.rank}</span>
                        <h3 style={{ margin: 0, fontSize: 16 }}>
                          {CAUSE_LABELS[h.cause]}
                        </h3>
                        <span className="mono" style={{ fontSize: 12, color: 'var(--ink-muted)' }}>
                          ({h.cause})
                        </span>
                      </div>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        <div className="meter" style={{ width: 84 }}>
                          <div style={{ width: `${Math.round(h.confidence * 100)}%`, background: 'var(--accent)' }} />
                        </div>
                        <span className="mono" style={{ fontSize: 12.5, fontWeight: 600 }}>
                          {Math.round(h.confidence * 100)}%
                        </span>
                      </div>
                    </div>

                    <p style={{ margin: '0 0 12px', color: 'var(--ink)', lineHeight: 1.6 }}>{h.summary}</p>

                    {h.missing_evidence && (
                      <div style={{ fontSize: 12.5, color: 'var(--amber)', marginBottom: 10 }}>
                        <strong>Bằng chứng còn thiếu: </strong>
                        {h.missing_evidence}
                      </div>
                    )}

                    {h.citations.length > 0 && (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                        <div style={{ fontSize: 11, fontWeight: 600, textTransform: 'uppercase', color: 'var(--ink-muted)' }}>
                          Trích dẫn nguyên văn (bấm để nhảy tới log)
                        </div>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                          {h.citations.map((cit, idx) => {
                            const ev = evById.get(cit.evidence_id);
                            return (
                              <button
                                key={`${h.id}-cit-${idx}`}
                                type="button"
                                className="citation-chip"
                                onClick={() => jumpToCitation(cit.evidence_id, cit.quote)}
                                data-testid="citation-chip"
                              >
                                <Quote size={12} aria-hidden="true" style={{ flex: 'none' }} />
                                <span style={{ fontWeight: 600 }}>[{ev ? EVIDENCE_LABELS[ev.kind] : cit.evidence_id}]</span>
                                <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: 360 }}>
                                  {cit.quote}
                                </span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}

                    <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--border)', fontSize: 11.5, color: 'var(--ink-muted)' }} className="mono">
                      model: {h.model} · prompt: {h.prompt_version} · analysis: #{h.analysis_no}
                    </div>
                  </article>
                ))
              )}
            </div>
          )}

          {/* Tab Panel: Evidence & Plain-Text Log Viewer */}
          {activeTab === 'evidence' && (
            <div role="tabpanel" aria-label="Bằng chứng và Log">
              <LogEvidenceViewer
                evidence={evidence}
                selectedId={selectedEvidenceId}
                onSelect={(id) => {
                  setSelectedEvidenceId(id);
                  setHighlightQuote(null);
                }}
                highlightQuote={highlightQuote}
              />
            </div>
          )}

          {/* Tab Panel: Lineage & Schema Diff */}
          {activeTab === 'lineage' && (
            <div role="tabpanel" aria-label="Lineage và Schema" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              <LineageDag
                pipeline={incident.pipeline}
                status={incident.status}
                failedAsset={(() => {
                  const lin = evidence.find((e) => e.kind === 'lineage');
                  if (!lin) return null;
                  try {
                    const parsed = JSON.parse(lin.content) as { failed_asset?: string };
                    return typeof parsed.failed_asset === 'string' ? parsed.failed_asset : null;
                  } catch {
                    return null;
                  }
                })()}
              />
              <SchemaDiffView evidence={evidence} />
            </div>
          )}

          {/* Tab Panel: Append-only Audit Timeline */}
          {activeTab === 'timeline' && (
            <div role="tabpanel" aria-label="Dòng thời gian Audit" className="card card-pad">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16, flexWrap: 'wrap', gap: 8 }}>
                <h3 style={{ margin: 0, fontSize: 15 }}>Sổ Audit chỉ thêm (append-only)</h3>
                <div style={{ display: 'flex', gap: 6 }}>
                  {['', 'system', 'agent', 'user'].map((a) => (
                    <button
                      key={a || 'all'}
                      type="button"
                      className={`btn btn-sm ${actorFilter === a ? 'btn-primary' : ''}`}
                      onClick={() => setActorFilter(a)}
                    >
                      {a || 'Tất cả'}
                    </button>
                  ))}
                </div>
              </div>

              {filteredTimeline.length === 0 ? (
                <p style={{ color: 'var(--ink-secondary)', margin: 0 }}>Chưa có sự kiện audit nào.</p>
              ) : (
                <div className="timeline" data-testid="audit-timeline">
                  {filteredTimeline.map((ev) => (
                    <div key={ev.seq} className="timeline-item">
                      <span className="timeline-dot" aria-hidden="true" />
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <span className="mono" style={{ fontWeight: 600, fontSize: 13 }}>
                          {ev.event_type}
                        </span>
                        <span className={`badge ${ev.actor_type === 'user' ? 'badge-emerald' : ev.actor_type === 'agent' ? 'badge-indigo' : 'badge-slate'}`} style={{ fontSize: 11 }}>
                          {ev.actor_type}: {ev.actor_id}
                        </span>
                        <span style={{ fontSize: 11.5, color: 'var(--ink-muted)' }}>
                          {formatDateTime(ev.created_at)}
                        </span>
                      </div>
                      {Object.keys(ev.payload).length > 0 && (
                        <div className="mono" style={{ marginTop: 6, fontSize: 11.5, color: 'var(--ink-secondary)', background: 'var(--bg-subtle)', padding: '6px 10px', borderRadius: 6, wordBreak: 'break-word' }}>
                          {typeof ev.payload.action_hash === 'string'
                            ? `action_hash=${formatShortHash(ev.payload.action_hash)} · `
                            : ''}
                          {JSON.stringify(ev.payload)}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>

        {/* Right Sticky HITL Approval Box */}
        <ApprovalPanel detail={detail} userRole={user.role} onRefresh={loadAll} />
      </div>
    </AppShell>
  );
}
