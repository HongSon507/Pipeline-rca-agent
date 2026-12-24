import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Loader2,
  ShieldAlert,
  XCircle,
} from 'lucide-react';
import { STATUS_LABELS, STATUS_TONE } from '@/lib/format';
import type { IncidentStatus } from '@/lib/types';

export function StatusBadge({ status }: { status: IncidentStatus }) {
  const tone = STATUS_TONE[status] ?? 'slate';
  const label = STATUS_LABELS[status] ?? status;

  let Icon = Clock;
  if (status === 'AWAITING_APPROVAL') Icon = ShieldAlert;
  else if (status === 'NEEDS_HUMAN') Icon = AlertTriangle;
  else if (status === 'RESOLVED' || status === 'SELF_RECOVERED') Icon = CheckCircle2;
  else if (status === 'CLOSED') Icon = XCircle;
  else Icon = Loader2;

  return (
    <span className={`badge badge-${tone}`}>
      <Icon size={13} aria-hidden="true" />
      {label}
    </span>
  );
}
