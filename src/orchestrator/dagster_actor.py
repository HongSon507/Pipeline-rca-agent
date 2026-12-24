"""DagsterActor (GraphQL write port) and InMemoryFakeOrchestrator for offline tests/demo."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from src.orchestrator.graphql import DagsterGraphQLClient, DagsterGraphQLError
from src.orchestrator.ports import (
    AssetCheckInfo,
    AssetMaterializationInfo,
    BackfillInfo,
    RunInfo,
    RunLogs,
)

logger = logging.getLogger(__name__)

_REEXECUTE_MUTATION = """
mutation Reexec($params: ReexecutionParams!) {
  launchRunReexecution(reexecutionParams: $params) {
    __typename
    ... on LaunchRunSuccess { run { runId } }
    ... on PythonError { message }
    ... on InvalidSubsetError { message }
    ... on RunConfigValidationInvalid { errors { message } }
  }
}
"""

_BACKFILL_MUTATION = """
mutation Backfill($params: LaunchBackfillParams!) {
  launchPartitionBackfill(backfillParams: $params) {
    __typename
    ... on LaunchBackfillSuccess { backfillId }
    ... on PythonError { message }
    ... on InvalidStepError { invalidStepKey }
    ... on InvalidSubsetError { message }
  }
}
"""


class DagsterActor:
    """Executes ONLY pre-approved retry/backfill mutations against Dagster GraphQL."""

    def __init__(self, *, timeout_seconds: float = 20.0) -> None:
        self._timeout_seconds = timeout_seconds

    def reexecute_run(
        self,
        *,
        dagster_url: str,
        parent_run_id: str,
        strategy: str,
        tags: dict[str, str],
    ) -> str:
        client = DagsterGraphQLClient(dagster_url, timeout_seconds=self._timeout_seconds)
        data = client.execute(
            _REEXECUTE_MUTATION,
            {
                "params": {
                    "parentRunId": parent_run_id,
                    "strategy": strategy,
                    "extraTags": [{"key": k, "value": v} for k, v in tags.items()],
                }
            },
        )
        res = data["launchRunReexecution"]
        if res.get("__typename") != "LaunchRunSuccess":
            raise DagsterGraphQLError(f"launchRunReexecution failed: {res}")
        return str(res["run"]["runId"])

    def launch_partition_backfill(
        self,
        *,
        dagster_url: str,
        asset_key: str,
        partition_names: list[str],
        tags: dict[str, str],
    ) -> str:
        client = DagsterGraphQLClient(dagster_url, timeout_seconds=self._timeout_seconds)
        data = client.execute(
            _BACKFILL_MUTATION,
            {
                "params": {
                    "assetSelection": [{"path": asset_key.split("/")}],
                    "partitionNames": partition_names,
                    "tags": [{"key": k, "value": v} for k, v in tags.items()],
                    "fromFailure": False,
                }
            },
        )
        res = data["launchPartitionBackfill"]
        if res.get("__typename") != "LaunchBackfillSuccess":
            raise DagsterGraphQLError(f"launchPartitionBackfill failed: {res}")
        return str(res["backfillId"])


class InMemoryFakeOrchestrator:
    """In-memory implementation of BOTH OrchestratorReader and OrchestratorActor for tests/demo."""

    def __init__(self) -> None:
        self.runs: dict[str, RunInfo] = {}
        self.logs: dict[str, RunLogs] = {}
        self.backfills: dict[str, BackfillInfo] = {}
        self.materializations: dict[tuple[str, str | None], AssetMaterializationInfo] = {}
        self.checks: dict[tuple[str, str | None], list[AssetCheckInfo]] = {}
        self.lineage: dict[str, dict[str, list[str]]] = {
            "gold_daily_revenue": {"upstream": ["silver_orders"], "downstream": []},
            "silver_orders": {"upstream": ["bronze_orders"], "downstream": ["gold_daily_revenue"]},
            "bronze_orders": {"upstream": ["raw_orders"], "downstream": ["silver_orders"]},
            "raw_orders": {"upstream": [], "downstream": ["bronze_orders"]},
        }
        self.launched_retries: list[dict[str, object]] = []
        self.launched_backfills: list[dict[str, object]] = []
        self.auto_succeed_on_launch: bool = True
        self.fail_tag_lookup: bool = False
        self.fail_on_actor_call: Exception | None = None

    # Reader methods
    def list_recent_runs(self, *, limit: int = 50, since: datetime | None = None) -> list[RunInfo]:
        items = list(self.runs.values())
        if since is not None:
            items = [r for r in items if (r.ended_at or r.started_at or datetime.min.replace(tzinfo=UTC)) >= since]
        items.sort(key=lambda r: r.started_at or datetime.min.replace(tzinfo=UTC), reverse=True)
        return items[:limit]

    def get_run_info(self, run_id: str) -> RunInfo | None:
        return self.runs.get(run_id)

    def get_run_logs(self, run_id: str) -> RunLogs:
        return self.logs.get(run_id, RunLogs(run_id=run_id, raw_text=""))

    def get_latest_materialization(
        self, asset_key: str, *, partition: str | None = None
    ) -> AssetMaterializationInfo | None:
        return self.materializations.get((asset_key, partition)) or self.materializations.get((asset_key, None))

    def get_asset_checks(self, asset_key: str, *, partition: str | None = None) -> list[AssetCheckInfo]:
        return list(self.checks.get((asset_key, partition), self.checks.get((asset_key, None), [])))

    def get_asset_lineage(self, asset_key: str) -> dict[str, list[str]]:
        return dict(self.lineage.get(asset_key, {"upstream": [], "downstream": []}))

    def find_active_runs_for_target(
        self, *, pipeline: str, partition: str | None = None, target_key: str | None = None
    ) -> list[RunInfo]:
        active = {"STARTED", "QUEUED", "STARTING"}
        out: list[RunInfo] = []
        for r in self.runs.values():
            if r.status not in active:
                continue
            if target_key and r.tags.get("target_key") == target_key:
                out.append(r)
                continue
            if r.pipeline_name == pipeline and (partition is None or r.partition == partition):
                out.append(r)
        return out

    def find_run_by_action_tag(self, action_id: str) -> RunInfo | None:
        if self.fail_tag_lookup:
            raise RuntimeError("Simulated Dagster lookup outage")
        for r in self.runs.values():
            if r.tags.get("action_id") == action_id:
                return r
        return None

    def find_backfill_by_action_tag(self, action_id: str) -> BackfillInfo | None:
        if self.fail_tag_lookup:
            raise RuntimeError("Simulated Dagster backfill lookup outage")
        for bf in self.backfills.values():
            if bf.tags.get("action_id") == action_id:
                return bf
        return None

    # Actor methods
    def reexecute_run(
        self,
        *,
        dagster_url: str,
        parent_run_id: str,
        strategy: str,
        tags: dict[str, str],
    ) -> str:
        if self.fail_on_actor_call is not None:
            raise self.fail_on_actor_call
        self.launched_retries.append(
            {"dagster_url": dagster_url, "parent_run_id": parent_run_id, "strategy": strategy, "tags": dict(tags)}
        )
        parent = self.runs.get(parent_run_id)
        new_id = f"run-retry-{uuid.uuid4().hex[:8]}"
        now = datetime.now(UTC)
        pipeline = parent.pipeline_name if parent else "daily_sales_pipeline"
        partition = parent.partition if parent else None
        status = "SUCCESS" if self.auto_succeed_on_launch else "STARTED"
        self.runs[new_id] = RunInfo(
            run_id=new_id,
            pipeline_name=pipeline,
            status=status,
            partition=partition,
            parent_run_id=parent_run_id,
            tags=dict(tags),
            started_at=now,
            ended_at=now if status == "SUCCESS" else None,
        )
        if self.auto_succeed_on_launch:
            self.materializations[("gold_daily_revenue", partition)] = AssetMaterializationInfo(
                asset_key="gold_daily_revenue",
                partition=partition,
                run_id=new_id,
                timestamp=now,
                metadata={"row_count": 5},
            )
            self.checks[("gold_daily_revenue", partition)] = [
                AssetCheckInfo(asset_key="gold_daily_revenue", check_name="unique_order_id", passed=True, run_id=new_id, timestamp=now)
            ]
        return new_id

    def launch_partition_backfill(
        self,
        *,
        dagster_url: str,
        asset_key: str,
        partition_names: list[str],
        tags: dict[str, str],
    ) -> str:
        if self.fail_on_actor_call is not None:
            raise self.fail_on_actor_call
        self.launched_backfills.append(
            {
                "dagster_url": dagster_url,
                "asset_key": asset_key,
                "partition_names": list(partition_names),
                "tags": dict(tags),
            }
        )
        bf_id = f"bf-{uuid.uuid4().hex[:8]}"
        now = datetime.now(UTC)
        status = "COMPLETED" if self.auto_succeed_on_launch else "REQUESTED"
        self.backfills[bf_id] = BackfillInfo(
            backfill_id=bf_id,
            status=status,
            partition_names=tuple(partition_names),
            tags=dict(tags),
        )
        if self.auto_succeed_on_launch:
            for part in partition_names:
                run_id = f"run-bf-{uuid.uuid4().hex[:6]}"
                self.runs[run_id] = RunInfo(
                    run_id=run_id,
                    pipeline_name="daily_sales_pipeline",
                    status="SUCCESS",
                    partition=part,
                    tags=dict(tags),
                    started_at=now,
                    ended_at=now,
                )
                self.materializations[(asset_key, part)] = AssetMaterializationInfo(
                    asset_key=asset_key,
                    partition=part,
                    run_id=run_id,
                    timestamp=now,
                    metadata={"row_count": 5},
                )
                self.checks[(asset_key, part)] = [
                    AssetCheckInfo(asset_key=asset_key, check_name="unique_order_id", passed=True, run_id=run_id, timestamp=now)
                ]
        return bf_id
