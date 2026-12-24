'use client';

import { useRouter } from 'next/navigation';
import { FormEvent, useState } from 'react';
import { AlertCircle, KeyRound, ShieldCheck } from 'lucide-react';
import { api } from '@/lib/api';

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await api.login(email.trim(), password);
      router.replace('/');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Đăng nhập thất bại.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="login-page">
      <div className="login-card">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 24 }}>
          <div className="brand-icon" style={{ width: 42, height: 42 }}>
            <ShieldCheck size={22} />
          </div>
          <div>
            <h1 style={{ margin: 0, fontSize: 20, letterSpacing: '-0.02em' }}>VSF Pipeline RCA</h1>
            <p style={{ margin: '2px 0 0', fontSize: 13, color: 'var(--ink-secondary)' }}>
              Giám sát dữ liệu &amp; phê duyệt HITL an toàn
            </p>
          </div>
        </div>

        {error && (
          <div className="banner banner-rose" role="alert">
            <AlertCircle size={16} aria-hidden="true" style={{ flex: 'none', marginTop: 2 }} />
            <span>{error}</span>
          </div>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div>
            <label htmlFor="email" style={{ display: 'block', fontSize: 12.5, fontWeight: 600, marginBottom: 6 }}>
              Email
            </label>
            <input
              id="email"
              type="email"
              required
              autoComplete="username"
              className="input"
              style={{ width: '100%' }}
              placeholder="oncall@vsf.local"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>

          <div>
            <label htmlFor="password" style={{ display: 'block', fontSize: 12.5, fontWeight: 600, marginBottom: 6 }}>
              Mật khẩu
            </label>
            <input
              id="password"
              type="password"
              required
              autoComplete="current-password"
              className="input"
              style={{ width: '100%' }}
              placeholder="••••••••"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </div>

          <button type="submit" className="btn btn-primary" disabled={loading} style={{ marginTop: 6, padding: '10px 14px' }}>
            <KeyRound size={15} aria-hidden="true" />
            {loading ? 'Đang xác thực...' : 'Đăng nhập'}
          </button>
        </form>

        <details style={{ marginTop: 22, fontSize: 12.5, color: 'var(--ink-secondary)' }}>
          <summary style={{ cursor: 'pointer', fontWeight: 500 }}>Tài khoản demo cục bộ</summary>
          <div style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 8 }}>
            <button
              type="button"
              className="btn btn-sm"
              style={{ justifyContent: 'space-between' }}
              onClick={() => {
                setEmail('oncall@vsf.local');
                setPassword('OnCall!2026');
              }}
            >
              <span><strong>On-call</strong> (có quyền duyệt)</span>
              <span className="mono">oncall@vsf.local</span>
            </button>
            <button
              type="button"
              className="btn btn-sm"
              style={{ justifyContent: 'space-between' }}
              onClick={() => {
                setEmail('viewer@vsf.local');
                setPassword('Viewer!2026');
              }}
            >
              <span><strong>Viewer</strong> (chỉ đọc)</span>
              <span className="mono">viewer@vsf.local</span>
            </button>
          </div>
        </details>
      </div>
    </main>
  );
}
