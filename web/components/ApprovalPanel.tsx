'use client';

import { useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { ApiError, api } from '@/lib/api';
import { ALL_CAUSES, CAUSE_LABELS, formatDateTime, formatShortHash } from '@/lib/format';
import type { ActionItem, Cause, IncidentDetailResponse, UserRole } from '@/lib/types';

interface ApprovalPanelProps {
  detail: IncidentDetailResponse;
  userRole: UserRole;
  onRefresh: () => Promise<void>;
}

export function ApprovalPanel({ detail, userRole, onRefresh }: ApprovalPanelProps) {
  const { incident, actions, approvals, playbook_guidance, has_unresolved_submitting } = detail;
  const isOnCall = userRole === 'on_call';

  const latestAction: ActionItem | undefined =
    actions.find((a) => a.analysis_no === incident.analysis_no && a.status === 'proposed') ?? actions[0];
  const latestApproval = latestAction ? approvals.find((ap) => ap.action_id === latestAction.id) : undefined;

  const [busy, setBusy] = useState(false);
  const [staleBanner, setStaleBanner] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [decisionMode, setDecisionMode] = useState<'approve' | 'reject'>('approve');
  const [reason, setReason] = useState('');
  const [closeCause, setCloseCause] = useState<Cause>(incident.top_cause ?? 'schema_change');
  const [closeNote, setCloseNote] = useState('');
  const [copied, setCopied] = useState(false);
  // U1: Snapshot the exact actionId + actionHash when opening the dialog so 5s polling can never swap what is signed!
  const [dialogSnapshot, setDialogSnapshot] = useState<{ actionId: string; actionHash: string } | null>(null);

  const decisionDialogRef = useRef<HTMLDialogElement | null>(null);
  const closeDialogRef = useRef<HTMLDialogElement | null>(null);

  function openDecisionDialog(mode: 'approve' | 'reject') {
    if (!latestAction) return;
    setDecisionMode(mode);
    setDialogSnapshot({ actionId: latestAction.id, actionHash: latestAction.action_hash });
    setReason('');
    setErrorMsg(null);
    decisionDialogRef.current?.showModal();
  }

  async function submitDecision() {
    if (!dialogSnapshot) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      await api.decideAction(dialogSnapshot.actionId, {
        decision: decisionMode,
        action_hash: dialogSnapshot.actionHash,
        reason: reason.trim() || undefined,
      });
      decisionDialogRef.current?.close('submitted');
      setDialogSnapshot(null);
      setStaleBanner(null);
      await onRefresh();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        decisionDialogRef.current?.close('conflict');
        setDialogSnapshot(null);
        setStaleBanner('Hành động đã thay đổi — vui lòng xem lại trước khi duyệt.');
        await onRefresh();
      } else {
        setErrorMsg(err instanceof Error ? err.message : 'Lỗi không xác định khi gửi quyết định.');
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleReanalyze() {
    setBusy(true);
    setErrorMsg(null);
    try {
      await api.reanalyzeIncident(incident.id);
      await onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Không thể yêu cầu phân tích lại.');
    } finally {
      setBusy(false);
    }
  }

  async function handleClose() {
    setBusy(true);
    setErrorMsg(null);
    try {
      await api.closeIncident(incident.id, closeCause, closeNote.trim() || undefined);
      closeDialogRef.current?.close('closed');
      await onRefresh();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Không thể đóng sự cố.');
    } finally {
      setBusy(false);
    }
  }

  async function copyHash(hash: string) {
    try {
      await navigator.clipboard.writeText(hash);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // clipboard unavailable
    }
  }

  const canDecide =
    isOnCall &&
    incident.status === 'AWAITING_APPROVAL' &&
    latestAction !== undefined &&
    latestAction.status === 'proposed' &&
    !has_unresolved_submitting;

  const partitions = Array.isArray(latestAction?.params.partitions)
    ? (latestAction?.params.partitions as string[]).join(', ')
    : incident.partition ?? '—';

  return (
    <div className="sticky-panel" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      {staleBanner && (
        <div className="banner banner-amber" role="alert" data-testid="stale-hash-banner">
          <AlertTriangle size={16} aria-hidden="true" style={{ flex: 'none', marginTop: 2 }} />
          <span>{staleBanner}</span>
        </div>
      )}

      {errorMsg && (
        <div className="banner banner-rose" role="alert">
          <XCircle size={16} aria-hidden="true" style={{ flex: 'none', marginTop: 2 }} />
          <span>{errorMsg}</span>
        </div>
      )}

      {has_unresolved_submitting && (
        <div className="banner banner-rose" role="alert">
          <ShieldAlert size={16} aria-hidden="true" style={{ flex: 'none', marginTop: 2 }} />
          <span>Đang có hành động ở trạng thái submitting chưa đối soát xong trên đích này. Khóa tạo hành động mới.</span>
        </div>
      )}

      <div className="card card-pad">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
          <ShieldCheck size={17} style={{ color: 'var(--accent)' }} aria-hidden="true" />
          <h2 style={{ margin: 0, fontSize: 15 }}>Hộp phê duyệt HITL</h2>
        </div>

        <div style={{ fontSize: 13, color: 'var(--ink-secondary)', background: 'var(--bg-subtle)', padding: '10px 12px', borderRadius: 8, marginBottom: 14 }}>
          <strong style={{ color: 'var(--ink)' }}>Playbook: </strong>
          {playbook_guidance}
        </div>

        {latestAction ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 13 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
              <span style={{ color: 'var(--ink-secondary)' }}>Hành động</span>
              <span className={`badge ${latestAction.type === 'retry' ? 'badge-indigo' : 'badge-amber'}`}>
                {latestAction.type.toUpperCase()}
              </span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
              <span style={{ color: 'var(--ink-secondary)' }}>Môi trường</span>
              <span className="mono">{latestAction.environment}</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
              <span style={{ color: 'var(--ink-secondary)' }}>Pipeline</span>
              <span className="mono">{latestAction.pipeline}</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
              <span style={{ color: 'var(--ink-secondary)' }}>Partition</span>
              <span className="mono">{partitions}</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
              <span style={{ color: 'var(--ink-secondary)' }}>Policy</span>
              <span className="mono">{latestAction.policy_version}</span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
              <span style={{ color: 'var(--ink-secondary)' }}>Trạng thái</span>
              <span className="mono">{latestAction.status}</span>
            </div>

            <div style={{ marginTop: 4, paddingTop: 10, borderTop: '1px solid var(--border)' }}>
              <div style={{ fontSize: 11, color: 'var(--ink-muted)', marginBottom: 4, textTransform: 'uppercase', fontWeight: 600 }}>
                action_hash (SHA-256)
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <code
                  className="mono"
                  data-testid="action-hash-display"
                  style={{
                    flex: 1,
                    fontSize: 11.5,
                    background: 'var(--bg-subtle)',
                    padding: '6px 8px',
                    borderRadius: 6,
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                  }}
                  title={latestAction.action_hash}
                >
                  {formatShortHash(latestAction.action_hash)}
                </code>
                <button
                  type="button"
                  className="btn btn-sm"
                  aria-label="Sao chép action_hash"
                  onClick={() => void copyHash(latestAction.action_hash)}
                >
                  {copied ? <Check size={13} /> : <Copy size={13} />}
                </button>
              </div>
            </div>

            {latestApproval && (
              <div className="banner banner-emerald" style={{ marginTop: 8, marginBottom: 0 }}>
                <CheckCircle2 size={15} aria-hidden="true" style={{ flex: 'none', marginTop: 2 }} />
                <div style={{ fontSize: 12 }}>
                  <strong>{latestApproval.decision === 'approve' ? 'Đã duyệt' : 'Đã từ chối'}</strong> bởi{' '}
                  {latestApproval.user_email ?? latestApproval.user_id} ({formatDateTime(latestApproval.decided_at)})
                  {latestApproval.reason ? <div style={{ marginTop: 2 }}>{latestApproval.reason}</div> : null}
                </div>
              </div>
            )}
          </div>
        ) : (
          <div style={{ fontSize: 13, color: 'var(--ink-secondary)' }}>
            Không có hành động tự động nào được đề xuất cho sự cố này (cấm retry hoặc cần kỹ sư xử lý thủ công).
          </div>
        )}

        {/* Role-gated controls: Viewer MUST NOT see any mutation buttons in DOM */}
        {isOnCall ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 16 }}>
            {canDecide && (
              <>
                <button
                  type="button"
                  className="btn btn-success"
                  disabled={busy}
                  onClick={() => openDecisionDialog('approve')}
                  data-testid="approve-action-btn"
                >
                  <CheckCircle2 size={15} aria-hidden="true" />
                  Phê duyệt &amp; Thực thi
                </button>
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={busy}
                  onClick={() => openDecisionDialog('reject')}
                  data-testid="reject-action-btn"
                >
                  <XCircle size={15} aria-hidden="true" />
                  Từ chối đề xuất
                </button>
              </>
            )}

            {(incident.status === 'NEEDS_HUMAN' || incident.status === 'AWAITING_APPROVAL') && (
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => void handleReanalyze()}
                data-testid="reanalyze-btn"
              >
                <RefreshCw size={14} aria-hidden="true" />
                Phân tích lại
              </button>
            )}

            {incident.status === 'NEEDS_HUMAN' && (
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy}
                onClick={() => closeDialogRef.current?.showModal()}
                data-testid="close-incident-btn"
              >
                Đóng &amp; Xác nhận nguyên nhân
              </button>
            )}
          </div>
        ) : (
          <div style={{ marginTop: 14, padding: '8px 10px', borderRadius: 6, background: 'var(--bg-subtle)', fontSize: 12, color: 'var(--ink-secondary)' }}>
            Bạn đang xem với quyền <strong>Viewer</strong> (chỉ đọc). Liên hệ kỹ sư On-call để phê duyệt hành động.
          </div>
        )}
      </div>

      {/* U2: Render mutation dialogs ONLY for On-call users; ZERO confirmation buttons in DOM for Viewer */}
      {isOnCall && (
        <>
          {/* Native <dialog> for Approve / Reject confirmation (Modern Web Guidance) */}
          <dialog
            ref={decisionDialogRef}
            aria-labelledby="decision-dialog-title"
            onClose={(e) => {
              e.currentTarget.returnValue = '';
            }}
          >
            <div className="dialog-body">
              <h1 id="decision-dialog-title" className="dialog-title">
                {decisionMode === 'approve' ? 'Xác nhận phê duyệt thực thi' : 'Xác nhận từ chối hành động'}
              </h1>
              <p style={{ margin: '0 0 12px', color: 'var(--ink-secondary)', fontSize: 13 }}>
                {decisionMode === 'approve'
                  ? `Hành động ${latestAction?.type.toUpperCase()} trên ${latestAction?.environment}/${latestAction?.pipeline} (${partitions}) sẽ được gắn với chữ ký hash dưới đây:`
                  : 'Hành động đề xuất sẽ bị hủy và sự cố chuyển sang NEEDS_HUMAN.'}
              </p>
              {dialogSnapshot && (
                <div className="mono" style={{ fontSize: 11.5, background: 'var(--bg-subtle)', padding: '8px 10px', borderRadius: 6, wordBreak: 'break-all', marginBottom: 14 }}>
                  action_hash: {dialogSnapshot.actionHash}
                </div>
              )}
              <label htmlFor="decision-reason" style={{ display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                Ghi chú (tùy chọn)
              </label>
              <textarea
                id="decision-reason"
                className="textarea"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder={decisionMode === 'approve' ? 'Đã kiểm tra nguồn và xác nhận an toàn.' : 'Lý do từ chối...'}
              />
              {errorMsg && (
                <p style={{ color: 'var(--rose)', fontSize: 12, marginTop: 8 }}>{errorMsg}</p>
              )}
            </div>
            <div className="dialog-footer">
              <form method="dialog">
                <button type="submit" value="cancel" className="btn" autoFocus>
                  Hủy
                </button>
              </form>
              <button
                type="button"
                className={`btn ${decisionMode === 'approve' ? 'btn-success' : 'btn-danger'}`}
                disabled={busy}
                onClick={() => void submitDecision()}
                data-testid="confirm-decision-btn"
              >
                {busy ? 'Đang gửi...' : decisionMode === 'approve' ? 'Xác nhận duyệt' : 'Xác nhận từ chối'}
              </button>
            </div>
          </dialog>

          {/* Native <dialog> for closing NEEDS_HUMAN incident */}
          <dialog
            ref={closeDialogRef}
            aria-labelledby="close-dialog-title"
            onClose={(e) => {
              e.currentTarget.returnValue = '';
            }}
          >
            <div className="dialog-body">
              <h1 id="close-dialog-title" className="dialog-title">
                Đóng sự cố &amp; Xác nhận nguyên nhân
              </h1>
              <label htmlFor="confirmed-cause" style={{ display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                Nguyên nhân đã xác nhận
              </label>
              <select
                id="confirmed-cause"
                className="select"
                style={{ width: '100%', marginBottom: 12 }}
                value={closeCause}
                onChange={(e) => setCloseCause(e.target.value as Cause)}
              >
                {ALL_CAUSES.map((c) => (
                  <option key={c} value={c}>
                    {CAUSE_LABELS[c]} ({c})
                  </option>
                ))}
              </select>
              <label htmlFor="close-note" style={{ display: 'block', fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                Ghi chú khắc phục thủ công
              </label>
              <textarea
                id="close-note"
                className="textarea"
                value={closeNote}
                onChange={(e) => setCloseNote(e.target.value)}
                placeholder="Mô tả thay đổi đã thực hiện..."
              />
            </div>
            <div className="dialog-footer">
              <form method="dialog">
                <button type="submit" value="cancel" className="btn" autoFocus>
                  Hủy
                </button>
              </form>
              <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void handleClose()}>
                Xác nhận đóng
              </button>
            </div>
          </dialog>
        </>
      )}
    </div>
  );
}
