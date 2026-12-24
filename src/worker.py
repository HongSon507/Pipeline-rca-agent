"""Background Worker executing detect -> collect -> RCA -> execute -> verify (Step 9a)."""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from pipelines.daily_sales import EXPECTED_SOURCE_SCHEMA
from src.agents.graph import build_rca_graph
from src.config import get_settings
from src.db.repository import (
    append_audit,
    claim_next_job,
    enqueue_job,
    finalize_llm_budget,
    get_daily_llm_cost_usd,
    reserve_llm_budget,
    to_incident,
    transition_incident,
)
from src.db.session import get_engine_and_factory
from src.db.tables import (
    ActionRow,
    EvidenceRow,
    HypothesisRow,
    IncidentRow,
    JobRow,
    WorkerStateRow,
)
from src.domain.hashing import compute_action_hash
from src.domain.models import (
    ActionStatus,
    ActionType,
    ActorType,
    IncidentStatus,
    JobKind,
    JobStatus,
    PolicyBundle,
)
from src.domain.policy import load_policies
from src.orchestrator.dagster_actor import DagsterActor, InMemoryFakeOrchestrator
from src.orchestrator.dagster_reader import DagsterReader
from src.orchestrator.ports import OrchestratorActor, OrchestratorReader
from src.probes.ports import SourceProbe
from src.services.collect import collect_incident_evidence
from src.services.detect import detect_once
from src.services.execute import execute_approved_action
from src.services.fake_llm import FakeLLMClient
from src.services.llm import LLMClient, OpenAILLMClient
from src.services.verify import verify_action_recovery

logger = logging.getLogger(__name__)


def _resolve_target_asset(incident_row: IncidentRow, policy: PolicyBundle) -> str:
    for exp in policy.expectations.expectations:
        if exp.environment == incident_row.environment and exp.pipeline == incident_row.pipeline:
            return exp.target_asset
    return "gold_daily_revenue"


def _process_collect_job(
    session: Session,
    incident_row: IncidentRow,
    *,
    reader: OrchestratorReader,
    probe: SourceProbe | None,
    policy: PolicyBundle,
) -> None:
    if IncidentStatus(incident_row.status) != IncidentStatus.COLLECTING:
        return
    target_asset = _resolve_target_asset(incident_row, policy)
    evidence, conditions = collect_incident_evidence(
        session,
        incident_row,
        reader=reader,
        probe=probe,
        target_asset=target_asset,
        baseline_schema=EXPECTED_SOURCE_SCHEMA if incident_row.pipeline == "daily_sales_pipeline" else None,
    )
    if not evidence:
        transition_incident(
            session,
            incident_row,
            IncidentStatus.NEEDS_HUMAN,
            actor_type=ActorType.SYSTEM,
            actor_id="worker",
            event_type="incident.needs_human",
            payload={"reason": "Không thu thập được bằng chứng."},
        )
        session.commit()
        return

    enqueue_job(
        session,
        incident_id=incident_row.id,
        kind=JobKind.ANALYZE,
        payload={
            "conditions": {
                "has_log_evidence": conditions.has_log_evidence,
                "source_data_available": conditions.source_data_available,
                "source_probe_ok": conditions.source_probe_ok,
                "conflicting_run_finished": conditions.conflicting_run_finished,
                "parent_incident_resolved": conditions.parent_incident_resolved,
                "parent_incident_open": conditions.parent_incident_open,
                "schema_diff_present": conditions.schema_diff_present,
                "credential_error_present": conditions.credential_error_present,
                "oom_present": conditions.oom_present,
                "check_failed_present": conditions.check_failed_present,
            }
        },
    )
    transition_incident(
        session,
        incident_row,
        IncidentStatus.ANALYZING,
        actor_type=ActorType.SYSTEM,
        actor_id="worker",
        event_type="incident.analyzing",
        payload={"evidence_count": len(evidence)},
    )
    session.commit()


def _process_analyze_job(
    session: Session,
    incident_row: IncidentRow,
    job: JobRow,
    *,
    llm: LLMClient,
    policy: PolicyBundle,
) -> None:
    from src.db.repository import to_evidence
    from src.gates.action_fit import MeasuredConditions

    if IncidentStatus(incident_row.status) != IncidentStatus.ANALYZING:
        return

    ev_rows = session.scalars(
        select(EvidenceRow).where(EvidenceRow.incident_id == incident_row.id).order_by(EvidenceRow.collected_at.asc())
    ).all()
    evidence = [to_evidence(r) for r in ev_rows]
    raw_cond = (job.payload_json or {}).get("conditions") or {}
    conditions = MeasuredConditions(
        has_log_evidence=bool(raw_cond.get("has_log_evidence", True)),
        source_data_available=bool(raw_cond.get("source_data_available", False)),
        source_probe_ok=bool(raw_cond.get("source_probe_ok", False)),
        conflicting_run_finished=bool(raw_cond.get("conflicting_run_finished", True)),
        parent_incident_resolved=bool(raw_cond.get("parent_incident_resolved", False)),
        parent_incident_open=bool(raw_cond.get("parent_incident_open", False)),
        schema_diff_present=bool(raw_cond.get("schema_diff_present", False)),
        credential_error_present=bool(raw_cond.get("credential_error_present", False)),
        oom_present=bool(raw_cond.get("oom_present", False)),
        check_failed_present=bool(raw_cond.get("check_failed_present", False)),
    )

    def _reserve(_inc, reserved_usd: float, model: str):
        # C5: Commit LLM budget reservation in its OWN transaction BEFORE calling the LLM!
        ledger = reserve_llm_budget(session, incident_row, reserved_usd=reserved_usd, model=model)
        session.commit()
        return ledger

    def _finalize(_inc, ledger, actual_usd: float):
        finalize_llm_budget(session, incident_row, ledger, actual_usd=actual_usd)
        session.commit()

    graph = build_rca_graph(
        llm=llm,
        limits=policy.limits,
        playbook=policy.playbook,
        on_reserve_budget=_reserve,
        on_finalize_budget=_finalize,
    )
    result = graph.invoke(
        {
            "incident": to_incident(incident_row),
            "evidence": evidence,
            "conditions": conditions,
            "daily_cost_usd": get_daily_llm_cost_usd(session),
        }
    )

    now = datetime.now(UTC)
    top_hyp_id: str | None = None
    hyps = result.get("hypotheses", [])
    for h in hyps:
        if top_hyp_id is None and h.rank == 1:
            top_hyp_id = h.id
        session.add(
            HypothesisRow(
                id=h.id,
                incident_id=incident_row.id,
                analysis_no=incident_row.analysis_no,
                rank=h.rank,
                cause=h.cause.value,
                summary=h.summary,
                citations_json=[{"evidence_id": c.evidence_id, "quote": c.quote} for c in h.citations],
                confidence=h.confidence,
                missing_evidence=h.missing_evidence,
                model=h.model,
                prompt_version=h.prompt_version,
                created_at=now,
            )
        )
    session.flush()

    action_fit = result.get("action_fit")
    if (
        result.get("final_status") == IncidentStatus.AWAITING_APPROVAL.value
        and action_fit is not None
        and action_fit.proposed_action_type is not None
    ):
        act_id = f"act-{uuid.uuid4().hex[:10]}"
        partitions = [incident_row.partition] if incident_row.partition else []
        params: dict[str, object] = {
            "strategy": action_fit.strategy or "FROM_FAILURE",
            "partitions": partitions,
        }
        if action_fit.proposed_action_type == ActionType.BACKFILL:
            params["asset_key"] = _resolve_target_asset(incident_row, policy)
        action_hash = compute_action_hash(
            action_id=act_id,
            incident_id=incident_row.id,
            analysis_no=incident_row.analysis_no,
            action_type=action_fit.proposed_action_type,
            environment=incident_row.environment,
            pipeline=incident_row.pipeline,
            params=params,
            parent_run_id=incident_row.run_id,
            code_version="v1",
            policy_version=policy.environments.policy_version,
        )
        session.add(
            ActionRow(
                id=act_id,
                incident_id=incident_row.id,
                hypothesis_id=top_hyp_id,
                analysis_no=incident_row.analysis_no,
                type=action_fit.proposed_action_type.value,
                environment=incident_row.environment,
                pipeline=incident_row.pipeline,
                params_json=params,
                parent_run_id=incident_row.run_id,
                code_version="v1",
                policy_version=policy.environments.policy_version,
                action_hash=action_hash,
                status=ActionStatus.PROPOSED.value,
                condition_matched=action_fit.condition_matched,
                created_at=now,
                updated_at=now,
            )
        )
        append_audit(
            session,
            incident_id=incident_row.id,
            actor_type=ActorType.AGENT,
            actor_id="rca-agent",
            event_type="action.proposed",
            payload={
                "action_id": act_id,
                "action_hash": action_hash,
                "type": action_fit.proposed_action_type.value,
                "condition_matched": action_fit.condition_matched,
            },
        )
        transition_incident(
            session,
            incident_row,
            IncidentStatus.AWAITING_APPROVAL,
            actor_type=ActorType.AGENT,
            actor_id="rca-agent",
            event_type="incident.awaiting_approval",
            payload={"action_id": act_id, "reason": action_fit.reason},
        )
    else:
        transition_incident(
            session,
            incident_row,
            IncidentStatus.NEEDS_HUMAN,
            actor_type=ActorType.AGENT,
            actor_id="rca-agent",
            event_type="incident.needs_human",
            payload={"reason": result.get("routing_reason", "Cần kỹ sư xem xét.")},
        )
    session.commit()


def process_next_job(
    session_factory: sessionmaker[Session],
    *,
    worker_id: str,
    reader: OrchestratorReader,
    actor: OrchestratorActor,
    llm: LLMClient,
    policy: PolicyBundle,
    actions_enabled: bool,
    probe: SourceProbe | None = None,
    lease_seconds: int = 120,
) -> bool:
    """Claim and process a single job; returns True if work was done."""
    with session_factory() as session:
        job = claim_next_job(session, worker_id=worker_id, lease_seconds=lease_seconds)
        if job is None:
            return False
        job_id = job.id
        job_kind = JobKind(job.kind)
        incident_id = job.incident_id
        session.commit()

    with session_factory() as session:
        job_row = session.get(JobRow, job_id)
        incident_row = session.get(IncidentRow, incident_id)
        if job_row is None or incident_row is None:
            return False
        try:
            if job_kind == JobKind.COLLECT:
                _process_collect_job(session, incident_row, reader=reader, probe=probe, policy=policy)
            elif job_kind == JobKind.ANALYZE:
                _process_analyze_job(session, incident_row, job_row, llm=llm, policy=policy)
            elif job_kind == JobKind.EXECUTE:
                action_id = str((job_row.payload_json or {}).get("action_id") or "")
                execute_approved_action(
                    session,
                    action_id=action_id,
                    reader=reader,
                    actor=actor,
                    policy=policy,
                    actions_enabled=actions_enabled,
                    probe=probe,
                )
                # M10: VERIFY job is now enqueued inside execute_approved_action atomically
            elif job_kind == JobKind.VERIFY:
                action_id = str((job_row.payload_json or {}).get("action_id") or "")
                verify_outcome = verify_action_recovery(session, action_id=action_id, reader=reader, limits=policy.limits)
                if verify_outcome.status == "still_running":
                    job_row.status = JobStatus.PENDING.value
                    job_row.lease_owner = None
                    job_row.lease_expires_at = None
                    job_row.updated_at = datetime.now(UTC)
                    session.commit()
                    return True

            job_row.status = JobStatus.SUCCEEDED.value
            job_row.lease_owner = None
            job_row.lease_expires_at = None
            job_row.updated_at = datetime.now(UTC)
            session.commit()
            return True
        except Exception as exc:
            logger.exception("Worker job %s failed: %s", job_id, exc)
            session.rollback()
            with session_factory() as err_session:
                bad_job = err_session.get(JobRow, job_id)
                if bad_job is not None:
                    bad_job.status = JobStatus.FAILED.value
                    bad_job.last_error = str(exc)[:500]
                    bad_job.updated_at = datetime.now(UTC)
                    err_session.commit()
            return False


def recover_unfinished_incidents(session: Session) -> int:
    """Re-enqueue jobs for incidents left in non-waiting states after a worker restart."""
    recovered = 0
    now = datetime.now(UTC)
    for inc in session.scalars(select(IncidentRow)).all():
        st = IncidentStatus(inc.status)
        if st not in {
            IncidentStatus.COLLECTING,
            IncidentStatus.ANALYZING,
            IncidentStatus.EXECUTING,
            IncidentStatus.VERIFYING,
        }:
            continue
        existing = session.scalar(
            select(JobRow).where(
                JobRow.incident_id == inc.id,
                JobRow.status.in_([JobStatus.PENDING.value, JobStatus.RUNNING.value]),
            )
        )
        if existing is not None:
            continue
        if st == IncidentStatus.COLLECTING:
            enqueue_job(session, incident_id=inc.id, kind=JobKind.COLLECT, payload={"recovered": True})
            recovered += 1
        elif st == IncidentStatus.ANALYZING:
            enqueue_job(session, incident_id=inc.id, kind=JobKind.ANALYZE, payload={"recovered": True})
            recovered += 1
        elif st in {IncidentStatus.EXECUTING, IncidentStatus.VERIFYING}:
            act = session.scalar(
                select(ActionRow)
                .where(ActionRow.incident_id == inc.id)
                .order_by(ActionRow.updated_at.desc())
                .limit(1)
            )
            if act is not None:
                kind = JobKind.VERIFY if st == IncidentStatus.VERIFYING else JobKind.EXECUTE
                enqueue_job(session, incident_id=inc.id, kind=kind, payload={"action_id": act.id, "recovered": True})
                recovered += 1

    # Also release expired worker heartbeats note
    if recovered:
        append_audit(
            session,
            incident_id=None,
            actor_type=ActorType.SYSTEM,
            actor_id="worker",
            event_type="worker.recovery_completed",
            payload={"recovered_count": recovered, "at": now.isoformat()},
        )
    session.commit()
    return recovered


def run_worker_loop() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    policy = load_policies(settings.policy_dir)
    _, factory = get_engine_and_factory(settings.database_url)

    sandbox_url = policy.environments.environments["sandbox"].dagster_url
    reader: OrchestratorReader
    actor: OrchestratorActor
    if settings.app_env == "development" and settings.use_fake_llm:
        fake = InMemoryFakeOrchestrator()
        reader, actor = fake, fake
    else:
        reader = DagsterReader(sandbox_url)
        actor = DagsterActor()

    llm: LLMClient = (
        FakeLLMClient()
        if settings.use_fake_llm
        else OpenAILLMClient(api_key=settings.openai_api_key, model_name=settings.model_name)
    )

    with factory() as session:
        rec = recover_unfinished_incidents(session)
        logger.info("Worker %s started (recovered=%d)", settings.worker_id, rec)

    while True:
        try:
            with factory() as session:
                ws = session.get(WorkerStateRow, settings.worker_id)
                if ws is None:
                    ws = WorkerStateRow(
                        worker_id=settings.worker_id,
                        heartbeat_at=datetime.now(UTC),
                        poll_cursor_json={},
                        status="healthy",
                    )
                    session.add(ws)
                else:
                    ws.heartbeat_at = datetime.now(UTC)
                    ws.status = "healthy"
                session.commit()

            if not isinstance(reader, InMemoryFakeOrchestrator):
                try:
                    with factory() as session:
                        detect_once(
                            session,
                            worker_id=settings.worker_id,
                            reader=reader,
                            expectations=policy.expectations,
                        )
                except Exception as det_exc:
                    # C4: Isolate detection failures so pending jobs continue processing
                    logger.exception("Worker detect cycle failed: %s", det_exc)

            while process_next_job(
                factory,
                worker_id=settings.worker_id,
                reader=reader,
                actor=actor,
                llm=llm,
                policy=policy,
                actions_enabled=settings.actions_enabled,
                lease_seconds=settings.worker_lease_seconds,
            ):
                pass
        except Exception as exc:
            logger.exception("Worker loop error: %s", exc)
        time.sleep(settings.worker_poll_interval_seconds)


if __name__ == "__main__":
    run_worker_loop()
