'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import { ArrowRight, CheckCircle2, Clock, Database, AlertTriangle } from 'lucide-react';
import { AppShell } from '@/components/AppShell';
import { ApiError, api } from '@/lib/api';
import { formatRelativeTime } from '@/lib/format';
import type { PipelineSummary, UserInfo } from '@/lib/types';

export default function PipelinesPage() {
  const router = useRouter();
  const [user, setUser] = useState<UserInfo | null>(null);
  const [pipelines, setPipelines] = useState<PipelineSummary[]>([]);

  useEffect(() => {
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => router.replace('/login'));
  }, [router]);

  useEffect(() => {
    if (!user) return;
    const load = () => {
      api
        .getPipelines()
        .then((res) => setPipelines(res))
        .catch((err) => {
          if (err instanceof ApiError && err.status === 401) {
            router.replace('/login');
          }
        });
    };
    load();
    const timer = window.setInterval(load, 5000);
    return () => window.clearInterval(timer);
  }, [user, router]);

  if (!user) return null;

  return (
    <AppShell user={user} title="Tổng quan Pipeline">
      <p style={{ margin: '0 0 18px', color: 'var(--ink-secondary)' }}>
        Theo dõi trạng thái run gần nhất, độ tươi dữ liệu (SLA) và số sự cố đang mở theo từng môi trường.
      </p>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: 16 }}>
        {pipelines.map((p) => {
          const isOk = p.freshness_status === 'healthy';
          const isWarn = p.freshness_status === 'warning';
          const tone = isOk ? 'emerald' : isWarn ? 'amber' : 'rose';
          return (
            <article key={`${p.environment}-${p.pipeline}`} className="card card-pad">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 10, marginBottom: 14 }}>
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <Database size={16} style={{ color: 'var(--accent)' }} aria-hidden="true" />
                    <h2 className="mono" style={{ margin: 0, fontSize: 15 }}>
                      {p.pipeline}
                    </h2>
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--ink-secondary)', marginTop: 3 }}>
                    Môi trường: <span className="mono">{p.environment}</span> · Asset: <span className="mono">{p.target_asset}</span>
                  </div>
                </div>
                <span className={`badge badge-${tone}`}>
                  {isOk ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
                  {p.freshness_status.toUpperCase()}
                </span>
              </div>

              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, fontSize: 12.5, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                <div>
                  <div style={{ color: 'var(--ink-muted)', fontSize: 11, fontWeight: 600 }}>RUN GẦN NHẤT</div>
                  <div className="mono" style={{ marginTop: 2 }}>
                    {p.last_run_status ?? 'UNKNOWN'}
                  </div>
                </div>
                <div>
                  <div style={{ color: 'var(--ink-muted)', fontSize: 11, fontWeight: 600 }}>CẬP NHẬT DỮ LIỆU</div>
                  <div style={{ marginTop: 2, display: 'flex', alignItems: 'center', gap: 4 }}>
                    <Clock size={12} aria-hidden="true" />
                    {p.last_materialized_at ? formatRelativeTime(p.last_materialized_at) : 'Chưa có'}
                  </div>
                </div>
              </div>

              <div style={{ marginTop: 16, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span style={{ fontSize: 12.5, color: p.open_incidents_count > 0 ? 'var(--rose)' : 'var(--ink-secondary)', fontWeight: 600 }}>
                  {p.open_incidents_count} sự cố đang mở
                </span>
                <Link href="/" className="btn btn-sm">
                  Xem sự cố
                  <ArrowRight size={13} aria-hidden="true" />
                </Link>
              </div>
            </article>
          );
        })}
      </div>
    </AppShell>
  );
}
