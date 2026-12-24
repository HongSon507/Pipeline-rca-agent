'use client';

import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Database,
  LogOut,
  Menu,
  ShieldCheck,
  User,
  X,
} from 'lucide-react';
import { api } from '@/lib/api';
import { formatUsd } from '@/lib/format';
import type { SystemStatus, UserInfo } from '@/lib/types';
import { ThemeToggle } from './ThemeToggle';

interface AppShellProps {
  user: UserInfo;
  children: React.ReactNode;
  title?: string;
}

export function AppShell({ user, children, title }: AppShellProps) {
  const pathname = usePathname();
  const router = useRouter();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [status, setStatus] = useState<SystemStatus | null>(null);

  useEffect(() => {
    let active = true;
    const load = () => {
      api
        .getSystemStatus()
        .then((res) => {
          if (active) setStatus(res);
        })
        .catch(() => {
          if (active) {
            setStatus((prev) => (prev ? { ...prev, worker_healthy: false } : prev));
          }
        });
    };
    load();
    const timer = window.setInterval(load, 5000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  async function handleLogout() {
    await api.logout().catch(() => undefined);
    router.replace('/login');
  }

  const dailyPct = status
    ? Math.min(100, (status.daily_llm_cost_usd / Math.max(0.01, status.daily_llm_budget_usd)) * 100)
    : 0;

  return (
    <div className="app-shell">
      <aside className={`sidebar ${drawerOpen ? 'open' : ''}`} aria-label="Điều hướng chính">
        <div className="brand">
          <div className="brand-icon" aria-hidden="true">
            <ShieldCheck size={19} />
          </div>
          <div style={{ minWidth: 0, flex: 1 }}>
            <div className="brand-title">VSF Pipeline RCA</div>
            <div className="brand-sub">Giám sát &amp; Phê duyệt HITL</div>
          </div>
          <button
            type="button"
            className="btn btn-ghost mobile-menu-btn"
            aria-label="Đóng menu"
            onClick={() => setDrawerOpen(false)}
          >
            <X size={16} />
          </button>
        </div>

        <nav className="nav-group">
          <Link
            href="/"
            className={`nav-link ${pathname === '/' || pathname.startsWith('/incidents') ? 'active' : ''}`}
            onClick={() => setDrawerOpen(false)}
          >
            <AlertTriangle size={16} aria-hidden="true" />
            <span>Sự cố</span>
          </Link>
          <Link
            href="/pipelines"
            className={`nav-link ${pathname === '/pipelines' ? 'active' : ''}`}
            onClick={() => setDrawerOpen(false)}
          >
            <Database size={16} aria-hidden="true" />
            <span>Tổng quan Pipeline</span>
          </Link>
        </nav>

        <div className="sidebar-footer">
          <div style={{ fontSize: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--ink-secondary)', marginBottom: 6 }}>
              <span>Ngân sách LLM ngày</span>
              <span className="mono">
                {status ? `${formatUsd(status.daily_llm_cost_usd)}/$${status.daily_llm_budget_usd.toFixed(0)}` : '—'}
              </span>
            </div>
            <div className="meter" aria-label="Mức sử dụng ngân sách LLM trong ngày">
              <div
                style={{
                  width: `${dailyPct}%`,
                  background: dailyPct > 85 ? 'var(--rose)' : dailyPct > 60 ? 'var(--amber)' : 'var(--accent)',
                }}
              />
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <span className="badge badge-slate" style={{ fontSize: 11 }}>
              <User size={12} aria-hidden="true" />
              {user.role === 'on_call' ? 'On-call' : 'Viewer'}
            </span>
            <ThemeToggle />
          </div>

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
            <span
              style={{
                fontSize: 12,
                color: 'var(--ink-secondary)',
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
              title={user.email}
            >
              {user.email}
            </span>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => void handleLogout()} title="Đăng xuất">
              <LogOut size={14} aria-hidden="true" />
            </button>
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="btn btn-ghost mobile-menu-btn"
              aria-label="Mở menu"
              onClick={() => setDrawerOpen(true)}
            >
              <Menu size={18} />
            </button>
            <strong style={{ fontSize: 15, letterSpacing: '-0.01em', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              {title ?? 'Trung tâm điều phối sự cố'}
            </strong>
          </div>

          <div className="topbar-right">
            {status && (
              <span
                className={`badge ${status.worker_healthy ? 'badge-emerald' : 'badge-rose'}`}
                title={
                  status.workers[0]
                    ? `Worker ${status.workers[0].worker_id} · cập nhật ${status.workers[0].age_seconds}s trước`
                    : 'Chưa có worker heartbeat'
                }
                data-testid="worker-heartbeat-pill"
              >
                <span className={`pulse-dot ${status.worker_healthy ? 'healthy' : 'stale'}`} aria-hidden="true" />
                <Activity size={12} aria-hidden="true" />
                {status.worker_healthy ? 'Worker hoạt động' : 'Worker gián đoạn'}
              </span>
            )}
            {status && !status.actions_enabled && (
              <span className="badge badge-amber">ACTIONS_ENABLED=false</span>
            )}
          </div>
        </header>

        <main className="content-wrap">
          {status && status.alerts.length > 0 && (
            <div className="banner banner-rose" role="alert">
              <AlertTriangle size={16} aria-hidden="true" style={{ flex: 'none', marginTop: 2 }} />
              <div>
                <strong>Cảnh báo hệ thống ({status.alerts.length}): </strong>
                {status.alerts.map((a) => a.message).join(' · ')}
              </div>
            </div>
          )}
          {children}
        </main>
      </div>
    </div>
  );
}
