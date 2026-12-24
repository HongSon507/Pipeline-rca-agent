import type { IncidentStatus } from '@/lib/types';

interface LineageDagProps {
  pipeline: string;
  status: IncidentStatus;
  failedAsset?: string | null;
}

const DEFAULT_ASSETS = [
  { id: 'raw_orders', label: 'raw_orders', layer: 'SOURCE' },
  { id: 'bronze_orders', label: 'bronze_orders', layer: 'BRONZE' },
  { id: 'silver_orders', label: 'silver_orders', layer: 'SILVER' },
  { id: 'gold_daily_revenue', label: 'gold_daily_revenue', layer: 'GOLD' },
];

export function LineageDag({ pipeline, status, failedAsset }: LineageDagProps) {
  const isHealthy = status === 'RESOLVED' || status === 'SELF_RECOVERED' || status === 'CLOSED';
  const failId = failedAsset ?? (pipeline === 'daily_sales_pipeline' ? 'silver_orders' : 'raw_orders');
  const failIdx = Math.max(
    0,
    DEFAULT_ASSETS.findIndex((a) => a.id === failId)
  );

  return (
    <div className="card card-pad">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, flexWrap: 'wrap', gap: 8 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 15 }}>Asset Lineage Graph</h3>
          <p style={{ margin: '2px 0 0', fontSize: 12, color: 'var(--ink-secondary)' }}>
            Phân tích phạm vi ảnh hưởng (blast radius) trên <span className="mono">{pipeline}</span>
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, fontSize: 11 }}>
          <span className="badge badge-emerald">Healthy</span>
          <span className="badge badge-rose">Failed</span>
          <span className="badge badge-amber">Stale downstream</span>
        </div>
      </div>

      <div style={{ overflowX: 'auto' }}>
        <svg viewBox="0 0 820 132" width="100%" style={{ minWidth: 560, display: 'block' }} role="img" aria-label="Sơ đồ phụ thuộc asset pipeline">
          <defs>
            <marker id="arrow-ok" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 1 L 8 5 L 0 9 z" fill="#64748b" />
            </marker>
          </defs>

          {DEFAULT_ASSETS.map((node, idx) => {
            const x = 16 + idx * 204;
            const y = 26;
            const state = isHealthy
              ? 'healthy'
              : idx < failIdx
              ? 'healthy'
              : idx === failIdx
              ? 'failed'
              : 'stale';
            const stroke = state === 'healthy' ? '#10b981' : state === 'failed' ? '#e11d48' : '#d97706';
            const badgeBg = state === 'healthy' ? '#ecfdf5' : state === 'failed' ? '#fff1f2' : '#fffbeb';
            const badgeText = state === 'healthy' ? 'HEALTHY' : state === 'failed' ? 'FAILED' : 'STALE';

            return (
              <g key={node.id}>
                {idx < DEFAULT_ASSETS.length - 1 && (
                  <line
                    x1={x + 174}
                    y1={y + 40}
                    x2={x + 204}
                    y2={y + 40}
                    stroke="#64748b"
                    strokeWidth="2"
                    strokeDasharray={state === 'failed' || state === 'stale' ? '5 4' : undefined}
                    markerEnd="url(#arrow-ok)"
                  />
                )}
                <rect
                  x={x}
                  y={y}
                  width="174"
                  height="80"
                  rx="10"
                  fill="var(--bg-surface)"
                  stroke={stroke}
                  strokeWidth="2"
                />
                <rect x={x} y={y} width="174" height="6" rx="3" fill={stroke} />
                <text x={x + 14} y={y + 28} fontSize="10" fontWeight="700" fill="var(--ink-muted)" letterSpacing="0.06em">
                  {node.layer}
                </text>
                <text x={x + 14} y={y + 48} fontSize="12.5" fontWeight="600" fill="var(--ink)" fontFamily="JetBrains Mono, monospace">
                  {node.label}
                </text>
                <rect x={x + 14} y={y + 56} width="64" height="16" rx="8" fill={badgeBg} />
                <text x={x + 46} y={y + 68} fontSize="9.5" fontWeight="700" fill={stroke} textAnchor="middle">
                  {badgeText}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
    </div>
  );
}
