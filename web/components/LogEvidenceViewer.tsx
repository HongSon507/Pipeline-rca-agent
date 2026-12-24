'use client';

import { useEffect, useRef } from 'react';
import { ShieldCheck, Scissors } from 'lucide-react';
import { EVIDENCE_LABELS, formatShortHash } from '@/lib/format';
import type { Evidence } from '@/lib/types';

interface LogEvidenceViewerProps {
  evidence: Evidence[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  highlightQuote: string | null;
}

function renderHighlightedLine(line: string, quote: string | null): React.ReactNode {
  if (!quote) return line;
  const idx = line.indexOf(quote);
  if (idx === -1) return line;
  return (
    <>
      {line.slice(0, idx)}
      <mark className="log-mark">{line.slice(idx, idx + quote.length)}</mark>
      {line.slice(idx + quote.length)}
    </>
  );
}

export function LogEvidenceViewer({ evidence, selectedId, onSelect, highlightQuote }: LogEvidenceViewerProps) {
  const highlightedRef = useRef<HTMLDivElement | null>(null);
  const current = evidence.find((e) => e.id === selectedId) ?? evidence[0] ?? null;

  useEffect(() => {
    if (highlightedRef.current) {
      highlightedRef.current.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }
  }, [selectedId, highlightQuote]);

  if (!current) {
    return (
      <div className="card card-pad" style={{ color: 'var(--ink-secondary)' }}>
        Chưa có gói bằng chứng nào cho sự cố này.
      </div>
    );
  }

  const lines = current.content.split('\n');
  let firstMatchAssigned = false;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
        {evidence.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`btn btn-sm ${item.id === current.id ? 'btn-primary' : ''}`}
            onClick={() => onSelect(item.id)}
          >
            {EVIDENCE_LABELS[item.kind] ?? item.kind}
          </button>
        ))}
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', fontSize: 12 }}>
        <span className="badge badge-emerald">
          <ShieldCheck size={12} aria-hidden="true" />
          Đã che bí mật
        </span>
        <span className="badge badge-slate mono">sha256: {formatShortHash(current.content_sha256)}</span>
        <span className="badge badge-slate mono">ref: {current.source_ref}</span>
        {current.truncated && (
          <span className="badge badge-amber">
            <Scissors size={12} aria-hidden="true" />
            Đã rút gọn (giữ lỗi đầu tiên)
          </span>
        )}
      </div>

      <div className="log-viewer" role="region" aria-label="Nội dung bằng chứng dạng văn bản thuần" data-testid="log-viewer">
        {lines.map((line, index) => {
          const isMatch = Boolean(highlightQuote && line.includes(highlightQuote));
          const attachRef = isMatch && !firstMatchAssigned;
          if (attachRef) firstMatchAssigned = true;

          return (
            <div
              key={`${current.id}-ln-${index}`}
              ref={attachRef ? highlightedRef : undefined}
              className={`log-line ${isMatch ? 'highlighted' : ''}`}
            >
              <span className="log-lineno">{index + 1}</span>
              <span className="log-text">{renderHighlightedLine(line, highlightQuote)}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
