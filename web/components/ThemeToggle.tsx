'use client';

import { useState } from 'react';
import { Monitor, Moon, Sun } from 'lucide-react';
import { api } from '@/lib/api';

type ThemeValue = 'light dark' | 'light' | 'dark';

export function ThemeToggle() {
  const [theme, setTheme] = useState<ThemeValue>(() => {
    if (typeof document === 'undefined') return 'light dark';
    const meta = document.querySelector('meta[name="color-scheme"]');
    const content = meta?.getAttribute('content');
    if (content === 'light' || content === 'dark' || content === 'light dark') {
      return content;
    }
    return 'light dark';
  });

  async function applyTheme(next: ThemeValue) {
    setTheme(next);
    const meta = document.querySelector('meta[name="color-scheme"]');
    if (meta) {
      meta.setAttribute('content', next);
    }
    await api.setTheme(next).catch(() => undefined);
  }

  return (
    <div className="theme-switch" role="group" aria-label="Chọn giao diện sáng/tối">
      <button
        type="button"
        className={`theme-btn ${theme === 'light' ? 'active' : ''}`}
        onClick={() => void applyTheme('light')}
        title="Giao diện sáng"
        aria-pressed={theme === 'light'}
      >
        <Sun size={13} aria-hidden="true" />
      </button>
      <button
        type="button"
        className={`theme-btn ${theme === 'dark' ? 'active' : ''}`}
        onClick={() => void applyTheme('dark')}
        title="Giao diện tối"
        aria-pressed={theme === 'dark'}
      >
        <Moon size={13} aria-hidden="true" />
      </button>
      <button
        type="button"
        className={`theme-btn ${theme === 'light dark' ? 'active' : ''}`}
        onClick={() => void applyTheme('light dark')}
        title="Theo hệ thống"
        aria-pressed={theme === 'light dark'}
      >
        <Monitor size={13} aria-hidden="true" />
      </button>
    </div>
  );
}
