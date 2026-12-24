import type { Evidence } from '@/lib/types';

export function SchemaDiffView({ evidence }: { evidence: Evidence[] }) {
  const schemaItems = evidence.filter((e) => e.kind === 'schema');
  if (schemaItems.length === 0) {
    return (
      <div className="card card-pad" style={{ color: 'var(--ink-secondary)' }}>
        Không ghi nhận chênh lệch schema cho sự cố này.
      </div>
    );
  }

  return (
    <div className="card card-pad">
      <h3 style={{ margin: '0 0 10px', fontSize: 15 }}>Schema Diff (So với baseline gần nhất)</h3>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
        {schemaItems.map((item) =>
          item.content.split('\n').map((line, i) => {
            const trimmed = line.trim();
            if (!trimmed || trimmed === 'schema diff:') return null;
            const isRemoved = trimmed.startsWith('-');
            const isAdded = trimmed.startsWith('+');
            const isChanged = trimmed.startsWith('~');
            const bg = isRemoved
              ? 'var(--rose-bg)'
              : isAdded
              ? 'var(--emerald-bg)'
              : isChanged
              ? 'var(--amber-bg)'
              : 'var(--bg-subtle)';
            const color = isRemoved
              ? 'var(--rose)'
              : isAdded
              ? 'var(--emerald)'
              : isChanged
              ? 'var(--amber)'
              : 'var(--ink-secondary)';
            return (
              <div
                key={`${item.id}-${i}`}
                className="mono"
                style={{
                  background: bg,
                  color,
                  padding: '8px 12px',
                  borderRadius: 6,
                  fontSize: 12.5,
                }}
              >
                {trimmed}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
