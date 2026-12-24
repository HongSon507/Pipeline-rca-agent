"""Evidence collector storing immutable, secret-redacted Evidence rows (Hard Rules #6, #9)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from src.db.repository import append_audit, to_evidence
from src.db.tables import EvidenceRow, IncidentRow
from src.domain.hashing import compute_evidence_sha256
from src.domain.models import ActorType, Evidence, EvidenceKind
from src.gates.action_fit import MeasuredConditions
from src.orchestrator.ports import OrchestratorReader
from src.probes.ports import SourceProbe
from src.services.redact import redact_secrets, truncate_preserving_error


def _save_evidence(
    session: Session,
    incident_id: str,
    kind: EvidenceKind,
    source_ref: str,
    raw_content: str,
    *,
    max_chars: int = 8000,
) -> Evidence:
    redacted = redact_secrets(raw_content)
    final_content, truncated = truncate_preserving_error(redacted, max_chars=max_chars)
    row = EvidenceRow(
        id=f"ev-{uuid.uuid4().hex[:10]}",
        incident_id=incident_id,
        kind=kind.value,
        source_ref=source_ref,
        content=final_content,
        content_sha256=compute_evidence_sha256(final_content),
        truncated=truncated,
        collected_at=datetime.now(UTC),
    )
    session.add(row)
    session.flush()
    return to_evidence(row)


def collect_incident_evidence(
    session: Session,
    incident_row: IncidentRow,
    *,
    reader: OrchestratorReader,
    probe: SourceProbe | None = None,
    target_asset: str = "gold_daily_revenue",
    baseline_schema: dict[str, str] | None = None,
) -> tuple[list[Evidence], MeasuredConditions]:
    """Collect redacted logs, run history, lineage, metrics, schema diff, and source probe."""
    collected: list[Evidence] = []

    # 1. Log evidence
    log_text = ""
    if incident_row.run_id:
        run_logs = reader.get_run_logs(incident_row.run_id)
        parts = [run_logs.raw_text]
        if run_logs.error_class or run_logs.error_message:
            parts.append(f"ERROR {run_logs.error_class or 'Error'}: {run_logs.error_message or ''}")
        if run_logs.stack_trace:
            parts.append(run_logs.stack_trace)
        log_text = "\n".join(p for p in parts if p).strip()
        if log_text:
            collected.append(_save_evidence(session, incident_row.id, EvidenceKind.LOG, incident_row.run_id, log_text))
    elif incident_row.error_signature:
        collected.append(
            _save_evidence(
                session,
                incident_row.id,
                EvidenceKind.LOG,
                "detector",
                f"Detected {incident_row.kind}: {incident_row.error_signature}",
            )
        )

    # 2. Lineage evidence
    lineage = reader.get_asset_lineage(target_asset)
    lineage_payload = {
        "target_asset": target_asset,
        "upstream": lineage.get("upstream", []),
        "downstream": lineage.get("downstream", []),
        "parent_incident_id": incident_row.parent_incident_id,
    }
    collected.append(
        _save_evidence(
            session,
            incident_row.id,
            EvidenceKind.LINEAGE,
            f"lineage:{target_asset}",
            json.dumps(lineage_payload, ensure_ascii=False, indent=2),
        )
    )

    # 3. Run history & conflicting run check
    recent = reader.list_recent_runs(limit=10)
    history_lines = [
        f"{r.run_id} pipeline={r.pipeline_name} partition={r.partition} status={r.status}" for r in recent
    ]
    if history_lines:
        collected.append(
            _save_evidence(session, incident_row.id, EvidenceKind.RUN_HISTORY, "dagster:runs", "\n".join(history_lines))
        )

    active_conflicts = reader.find_active_runs_for_target(
        pipeline=incident_row.pipeline,
        partition=incident_row.partition,
    )
    conflicting_run_finished = len(active_conflicts) == 0

    # 4. Materialization metric
    mat = reader.get_latest_materialization(target_asset, partition=incident_row.partition)
    if mat is not None:
        metric_text = json.dumps(
            {
                "asset": target_asset,
                "partition": mat.partition,
                "run_id": mat.run_id,
                "timestamp": mat.timestamp.isoformat(),
                "metadata": mat.metadata,
            },
            ensure_ascii=False,
            indent=2,
        )
        collected.append(_save_evidence(session, incident_row.id, EvidenceKind.METRIC, f"mat:{target_asset}", metric_text))

    # 5. Read-only SourceProbe & schema diff
    source_probe_ok = False
    source_data_available = False
    schema_diff_present = False
    if probe is not None:
        conn_res = probe.check_connectivity(incident_row.environment, incident_row.pipeline)
        source_probe_ok = conn_res.ok
        watermark = probe.get_watermark(incident_row.environment, incident_row.pipeline)
        if incident_row.partition:
            source_data_available = probe.has_partition_data(
                incident_row.environment, incident_row.pipeline, incident_row.partition
            )
        current_schema = probe.get_schema(incident_row.environment, incident_row.pipeline)
        probe_text = (
            f"connectivity_ok={source_probe_ok}\n"
            f"detail={conn_res.detail}\n"
            f"watermark={watermark}\n"
            f"partition={incident_row.partition}\n"
            f"has_partition_data={source_data_available}"
        )
        collected.append(
            _save_evidence(session, incident_row.id, EvidenceKind.SOURCE_PROBE, "source_probe", probe_text)
        )

        if baseline_schema is not None and current_schema:
            removed = sorted(set(baseline_schema) - set(current_schema))
            added = sorted(set(current_schema) - set(baseline_schema))
            type_changed = sorted(
                col for col in set(baseline_schema) & set(current_schema) if baseline_schema[col] != current_schema[col]
            )
            schema_diff_present = bool(removed or added or type_changed)
            diff_lines = ["schema diff:"]
            for col in removed:
                diff_lines.append(f"- removed/missing column: {col} ({baseline_schema[col]})")
            for col in added:
                diff_lines.append(f"+ added column: {col} ({current_schema[col]})")
            for col in type_changed:
                diff_lines.append(f"~ type changed: {col} {baseline_schema[col]} -> {current_schema[col]}")
            if len(diff_lines) == 1:
                diff_lines.append("no schema diff detected")
            collected.append(
                _save_evidence(
                    session,
                    incident_row.id,
                    EvidenceKind.SCHEMA,
                    "schema_diff:raw_orders",
                    "\n".join(diff_lines),
                )
            )

    parent_resolved = False
    parent_open = False
    if incident_row.parent_incident_id:
        parent = session.get(IncidentRow, incident_row.parent_incident_id)
        if parent is not None:
            parent_resolved = parent.status == "RESOLVED"
            parent_open = parent.status not in {"RESOLVED", "SELF_RECOVERED", "CLOSED"}

    append_audit(
        session,
        incident_id=incident_row.id,
        actor_type=ActorType.SYSTEM,
        actor_id="collector",
        event_type="evidence.collected",
        payload={"count": len(collected), "kinds": [e.kind.value for e in collected]},
    )
    session.flush()

    combined_log_low = "\n".join(e.content.lower() for e in collected if e.kind == EvidenceKind.LOG)
    credential_error_present = any(
        tok in combined_log_low for tok in ("http 401", "http 403", "unauthorized", "token expired")
    )
    oom_present = any(tok in combined_log_low for tok in ("memoryerror", "oomkilled", "out of memory"))
    check_failed_present = incident_row.kind == "check_failed" or "asset check failed" in combined_log_low

    conditions = MeasuredConditions(
        has_log_evidence=any(e.kind in {EvidenceKind.LOG, EvidenceKind.SOURCE_PROBE} for e in collected),
        source_data_available=source_data_available,
        source_probe_ok=source_probe_ok,
        conflicting_run_finished=conflicting_run_finished,
        parent_incident_resolved=parent_resolved,
        parent_incident_open=parent_open,
        schema_diff_present=schema_diff_present,
        credential_error_present=credential_error_present,
        oom_present=oom_present,
        check_failed_present=check_failed_present,
    )
    return collected, conditions
