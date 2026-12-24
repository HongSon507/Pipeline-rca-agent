"""Read-only Dagster 1.13.25 GraphQL adapter implementing OrchestratorReader."""

from __future__ import annotations

from datetime import UTC, datetime

from src.orchestrator.graphql import DagsterGraphQLClient, DagsterGraphQLError
from src.orchestrator.ports import (
    AssetCheckInfo,
    AssetMaterializationInfo,
    BackfillInfo,
    RunInfo,
    RunLogs,
)

_LIST_RUNS_QUERY = """
query ListRuns($limit: Int!) {
  runsOrError(limit: $limit) {
    __typename
    ... on Runs {
      results {
        runId
        pipelineName
        status
        parentRunId
        startTime
        endTime
        tags { key value }
      }
    }
  }
}
"""

_RUN_LOGS_QUERY = """
query RunLogs($runId: ID!) {
  logsForRun(runId: $runId, limit: 300) {
    __typename
    ... on EventConnection {
      events {
        __typename
        ... on ExecutionStepFailureEvent {
          message
          error {
            className
            message
            stack
            cause { className message stack }
          }
        }
        ... on LogMessageEvent { message level }
      }
    }
  }
}
"""

_FIND_BACKFILLS_QUERY = """
query Backfills($limit: Int!) {
  partitionBackfillsOrError(limit: $limit) {
    __typename
    ... on PartitionBackfills {
      results { id status partitionNames tags { key value } }
    }
  }
}
"""


def _parse_ts(raw: float | int | None) -> datetime | None:
    if raw is None:
        return None
    return datetime.fromtimestamp(float(raw), tz=UTC)


def _tags_map(tags_list: list[dict[str, str]] | None) -> dict[str, str]:
    return {str(t["key"]): str(t["value"]) for t in (tags_list or []) if "key" in t and "value" in t}


class DagsterReader:
    """Strictly read-only GraphQL client implementing OrchestratorReader."""

    def __init__(self, endpoint_url: str, *, timeout_seconds: float = 15.0) -> None:
        self._client = DagsterGraphQLClient(endpoint_url, timeout_seconds=timeout_seconds)

    def _to_run_info(self, raw: dict) -> RunInfo:
        tags = _tags_map(raw.get("tags"))
        return RunInfo(
            run_id=str(raw["runId"]),
            pipeline_name=str(raw["pipelineName"]),
            status=str(raw["status"]),
            partition=tags.get("dagster/partition"),
            parent_run_id=raw.get("parentRunId"),
            code_version=tags.get("code_version"),
            tags=tags,
            started_at=_parse_ts(raw.get("startTime")),
            ended_at=_parse_ts(raw.get("endTime")),
        )

    def list_recent_runs(self, *, limit: int = 50, since: datetime | None = None) -> list[RunInfo]:
        data = self._client.execute(_LIST_RUNS_QUERY, {"limit": limit})
        node = data["runsOrError"]
        if node.get("__typename") != "Runs":
            raise DagsterGraphQLError(f"runsOrError returned {node.get('__typename')}: {node}")
        results = node.get("results", [])
        runs = [self._to_run_info(r) for r in results]
        if since is not None:
            runs = [r for r in runs if (r.ended_at or r.started_at or datetime.min.replace(tzinfo=UTC)) >= since]
        return runs

    def get_run_info(self, run_id: str) -> RunInfo | None:
        query = """
        query GetRun($runId: ID!) {
          runOrError(runId: $runId) {
            __typename
            ... on Run {
              runId
              pipelineName
              status
              parentRunId
              startTime
              endTime
              tags { key value }
            }
          }
        }
        """
        data = self._client.execute(query, {"runId": run_id})
        node = data["runOrError"]
        if node.get("__typename") != "Run":
            return None
        return self._to_run_info(node)

    def get_run_logs(self, run_id: str) -> RunLogs:
        data = self._client.execute(_RUN_LOGS_QUERY, {"runId": run_id})
        conn = data["logsForRun"]
        if conn.get("__typename") != "EventConnection":
            raise DagsterGraphQLError(f"logsForRun returned {conn.get('__typename')}: {conn}")
        events = conn.get("events", [])
        lines: list[str] = []
        error_class: str | None = None
        error_message: str | None = None
        stack_parts: list[str] = []
        for ev in events:
            tname = ev.get("__typename")
            if tname == "LogMessageEvent":
                lines.append(f"{ev.get('level', 'INFO')} {ev.get('message', '')}")
            elif tname == "ExecutionStepFailureEvent":
                lines.append(f"ERROR {ev.get('message', '')}")
                err = ev.get("error") or {}
                cause = err.get("cause") or {}
                if error_class is None:
                    # Per ADR 001: top-level className is always DagsterExecutionStepExecutionError;
                    # prefer error.cause.className when available to distinguish MemoryError vs ValueError.
                    error_class = cause.get("className") or err.get("className")
                    error_message = cause.get("message") or err.get("message") or ev.get("message")
                if err.get("stack"):
                    stack_parts.extend(str(s) for s in err["stack"])
                if cause.get("stack"):
                    stack_parts.extend(str(s) for s in cause["stack"])
        return RunLogs(
            run_id=run_id,
            raw_text="\n".join(lines),
            error_class=error_class,
            error_message=error_message,
            stack_trace="\n".join(stack_parts),
        )

    def get_latest_materialization(
        self, asset_key: str, *, partition: str | None = None
    ) -> AssetMaterializationInfo | None:
        query = """
        query AssetMat($key: AssetKeyInput!, $partitions: [String!]) {
          assetOrError(assetKey: $key) {
            __typename
            ... on Asset {
              assetMaterializations(limit: 1, partitions: $partitions) {
                runId
                partition
                timestamp
                metadataEntries {
                  __typename
                  label
                  ... on IntMetadataEntry { intValue }
                  ... on FloatMetadataEntry { floatValue }
                  ... on TextMetadataEntry { text }
                }
              }
            }
          }
        }
        """
        vars_dict: dict[str, object] = {"key": {"path": asset_key.split("/")}}
        if partition is not None:
            vars_dict["partitions"] = [partition]
        data = self._client.execute(query, vars_dict)
        asset = data["assetOrError"]
        mats = asset.get("assetMaterializations", []) if asset.get("__typename") == "Asset" else []
        if not mats:
            return None
        m = mats[0]
        metadata: dict[str, object] = {}
        for entry in m.get("metadataEntries", []):
            label = entry.get("label")
            if "intValue" in entry:
                metadata[label] = entry["intValue"]
            elif "floatValue" in entry:
                metadata[label] = entry["floatValue"]
            elif "text" in entry:
                metadata[label] = entry["text"]
        return AssetMaterializationInfo(
            asset_key=asset_key,
            partition=m.get("partition"),
            run_id=str(m["runId"]),
            timestamp=datetime.fromtimestamp(float(m["timestamp"]) / 1000.0, tz=UTC),
            metadata=metadata,
        )

    def get_asset_checks(self, asset_key: str, *, partition: str | None = None) -> list[AssetCheckInfo]:
        # C4: In Dagster 1.13.25, assetChecksOrError lives under AssetNode, NOT root Query!
        query = """
        query AssetChecks($key: AssetKeyInput!) {
          assetNodeOrError(assetKey: $key) {
            __typename
            ... on AssetNode {
              assetChecksOrError {
                __typename
                ... on AssetChecks {
                  checks {
                    name
                    executionForLatestMaterialization {
                      status
                      runId
                    }
                  }
                }
              }
            }
          }
        }
        """
        data = self._client.execute(query, {"key": {"path": asset_key.split("/")}})
        node = data["assetNodeOrError"]
        if node.get("__typename") != "AssetNode":
            raise DagsterGraphQLError(f"assetNodeOrError returned {node.get('__typename')}: {node}")
        checks_node = node.get("assetChecksOrError") or {}
        if checks_node.get("__typename") != "AssetChecks":
            raise DagsterGraphQLError(f"assetChecksOrError returned {checks_node.get('__typename')}: {checks_node}")
        checks = checks_node.get("checks", [])
        out: list[AssetCheckInfo] = []
        for chk in checks:
            latest = chk.get("executionForLatestMaterialization")
            if latest is None:
                continue
            out.append(
                AssetCheckInfo(
                    asset_key=asset_key,
                    check_name=str(chk["name"]),
                    passed=str(latest.get("status")) == "SUCCEEDED",
                    run_id=latest.get("runId"),
                )
            )
        return out

    def get_asset_lineage(self, asset_key: str) -> dict[str, list[str]]:
        query = """
        query AssetLineage($key: AssetKeyInput!) {
          assetNodeOrError(assetKey: $key) {
            __typename
            ... on AssetNode {
              dependencyKeys { path }
              dependedByKeys { path }
            }
          }
        }
        """
        data = self._client.execute(query, {"key": {"path": asset_key.split("/")}})
        node = data["assetNodeOrError"]
        if node.get("__typename") != "AssetNode":
            return {"upstream": [], "downstream": []}
        return {
            "upstream": ["/".join(k["path"]) for k in node.get("dependencyKeys", [])],
            "downstream": ["/".join(k["path"]) for k in node.get("dependedByKeys", [])],
        }

    def find_active_runs_for_target(
        self, *, pipeline: str, partition: str | None = None, target_key: str | None = None
    ) -> list[RunInfo]:
        runs = self.list_recent_runs(limit=100)
        active_statuses = {"NOT_STARTED", "QUEUED", "STARTING", "STARTED", "CANCELING"}
        matched: list[RunInfo] = []
        for r in runs:
            if r.status not in active_statuses:
                continue
            if target_key and r.tags.get("target_key") == target_key:
                matched.append(r)
                continue
            if r.pipeline_name == pipeline and (partition is None or r.partition == partition):
                matched.append(r)
        return matched

    def find_run_by_action_tag(self, action_id: str) -> RunInfo | None:
        query = """
        query FindRun($filter: RunsFilter) {
          runsOrError(filter: $filter, limit: 5) {
            __typename
            ... on Runs {
              results {
                runId
                pipelineName
                status
                parentRunId
                startTime
                endTime
                tags { key value }
              }
            }
          }
        }
        """
        data = self._client.execute(query, {"filter": {"tags": [{"key": "action_id", "value": action_id}]}})
        node = data["runsOrError"]
        if node.get("__typename") != "Runs":
            raise DagsterGraphQLError(f"runsOrError tag lookup failed: {node}")
        results = node.get("results", [])
        return self._to_run_info(results[0]) if results else None

    def find_backfill_by_action_tag(self, action_id: str) -> BackfillInfo | None:
        data = self._client.execute(_FIND_BACKFILLS_QUERY, {"limit": 200})
        node = data["partitionBackfillsOrError"]
        if node.get("__typename") != "PartitionBackfills":
            raise DagsterGraphQLError(f"partitionBackfillsOrError failed: {node}")
        for bf in node.get("results", []):
            tags = _tags_map(bf.get("tags"))
            if tags.get("action_id") == action_id:
                return BackfillInfo(
                    backfill_id=str(bf["id"]),
                    status=str(bf["status"]),
                    partition_names=tuple(str(p) for p in bf.get("partitionNames", [])),
                    tags=tags,
                )
        return None
