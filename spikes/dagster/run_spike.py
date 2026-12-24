"""Reproducible Dagster 1.13.25 GraphQL spike for Step 2 ADR measurements.

Uses dagster_graphql.test.utils.execute_dagster_graphql against a temporary
DagsterInstance and WorkspaceProcessContext loading spikes/dagster/defs.py.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

from dagster import DagsterInstance, execute_job, reconstructable
from dagster._core.workspace.context import WorkspaceProcessContext
from dagster._core.workspace.load_target import PythonFileTarget
from dagster_graphql.test.utils import execute_dagster_graphql


def _get_spike_job():
    defs_dir = str(Path(__file__).resolve().parent)
    if defs_dir not in sys.path:
        sys.path.insert(0, defs_dir)
    import defs as spike_defs_mod

    return spike_defs_mod.defs.resolve_job_def("spike_orders_job")


def _exec_gql(req_ctx, query: str, variables: dict | None = None) -> dict:
    res = execute_dagster_graphql(req_ctx, query, variables or {})
    if res.errors:
        raise RuntimeError(f"GraphQL errors: {[str(e) for e in res.errors]}")
    return dict(res.data or {})


def main() -> int:
    defs_path = Path(__file__).resolve().parent / "defs.py"
    dagster_home = Path(tempfile.mkdtemp(prefix="vsf-dagster-spike-"))
    results: dict[str, object] = {}

    try:
        with DagsterInstance.local_temp(str(dagster_home)) as instance:
            with WorkspaceProcessContext(
                instance=instance,
                workspace_load_target=PythonFileTarget(
                    python_file=str(defs_path),
                    attribute="defs",
                    working_directory=str(defs_path.parent),
                    location_name="vsf_spike",
                ),
            ) as workspace_ctx:
                req_ctx = workspace_ctx.create_request_context()

                # 1. Execute failing runs (ValueError vs MemoryError) and healthy run
                val_res = execute_job(
                    reconstructable(_get_spike_job),
                    instance=instance,
                    run_config={"ops": {"spike_orders": {"config": {"fail_mode": "value_error"}}}},
                    tags={"dagster/partition": "2026-12-10", "origin": "spike-val"},
                    raise_on_error=False,
                )
                oom_res = execute_job(
                    reconstructable(_get_spike_job),
                    instance=instance,
                    run_config={"ops": {"spike_orders": {"config": {"fail_mode": "memory_error"}}}},
                    tags={"dagster/partition": "2026-12-11", "origin": "spike-oom"},
                    raise_on_error=False,
                )
                ok_res = execute_job(
                    reconstructable(_get_spike_job),
                    instance=instance,
                    run_config={"ops": {"spike_orders": {"config": {"fail_mode": "none"}}}},
                    tags={"dagster/partition": "2026-12-12", "origin": "spike-ok"},
                    raise_on_error=False,
                )

                # 2. Query logsForRun and metadata via Dagster 1.13.25 GraphQL schema
                logs_query = """
                query Logs($runId: ID!) {
                  logsForRun(runId: $runId, limit: 200) {
                    __typename
                    ... on EventConnection {
                      events {
                        __typename
                        ... on ExecutionStepFailureEvent {
                          message
                          error { className message stack }
                        }
                        ... on MaterializationEvent {
                          metadataEntries {
                            __typename
                            label
                            ... on IntMetadataEntry { intValue }
                            ... on FloatMetadataEntry { floatValue }
                            ... on TextMetadataEntry { text }
                          }
                        }
                        ... on LogMessageEvent { message level }
                      }
                    }
                  }
                }
                """

                def _summarize_logs(run_id: str) -> dict:
                    data = _exec_gql(req_ctx, logs_query, {"runId": run_id})
                    events = data["logsForRun"]["events"]
                    failures = [e for e in events if e["__typename"] == "ExecutionStepFailureEvent"]
                    mats = [e for e in events if e["__typename"] == "MaterializationEvent"]
                    log_msgs = [e for e in events if e["__typename"] == "LogMessageEvent"]
                    return {
                        "total_events": len(events),
                        "log_message_count": len(log_msgs),
                        "failures": [
                            {
                                "className": (f.get("error") or {}).get("className"),
                                "message": f.get("message"),
                                "has_stack": bool((f.get("error") or {}).get("stack")),
                            }
                            for f in failures
                        ],
                        "materialization_labels": [
                            [entry["label"] for entry in m.get("metadataEntries", [])] for m in mats
                        ],
                    }

                results["value_error_run"] = {"success": val_res.success, "logs": _summarize_logs(val_res.run_id)}
                results["memory_error_run"] = {"success": oom_res.success, "logs": _summarize_logs(oom_res.run_id)}
                results["success_run"] = {"success": ok_res.success, "logs": _summarize_logs(ok_res.run_id)}

                # 3. Verify launchRunReexecution preserves 3 mandatory tags + runsOrError lookup
                reexec_mutation = """
                mutation Reexec($params: ReexecutionParams!) {
                  launchRunReexecution(reexecutionParams: $params) {
                    __typename
                    ... on LaunchRunSuccess { run { runId parentRunId tags { key value } } }
                    ... on PythonError { message }
                  }
                }
                """
                retry_tags = [
                    {"key": "action_id", "value": "act-spike-retry-001"},
                    {"key": "incident_id", "value": "inc-spike-001"},
                    {"key": "target_key", "value": "tgt-spike-2026-12-10"},
                ]
                reexec_data = _exec_gql(
                    req_ctx,
                    reexec_mutation,
                    {"params": {"parentRunId": val_res.run_id, "strategy": "FROM_FAILURE", "extraTags": retry_tags}},
                )
                find_run_query = """
                query FindRun($filter: RunsFilter) {
                  runsOrError(filter: $filter, limit: 10) {
                    __typename
                    ... on Runs {
                      results { runId parentRunId status tags { key value } }
                    }
                  }
                }
                """
                found_runs = _exec_gql(
                    req_ctx,
                    find_run_query,
                    {"filter": {"tags": [{"key": "action_id", "value": "act-spike-retry-001"}]}},
                )["runsOrError"].get("results", [])
                results["reexecution"] = {
                    "mutation_typename": reexec_data["launchRunReexecution"]["__typename"],
                    "found_by_action_id_count": len(found_runs),
                    "tags_preserved": {
                        k: any(t["key"] == k and t["value"] == v for t in found_runs[0]["tags"])
                        for k, v in (
                            ("action_id", "act-spike-retry-001"),
                            ("incident_id", "inc-spike-001"),
                            ("target_key", "tgt-spike-2026-12-10"),
                        )
                    }
                    if found_runs
                    else {},
                    "parent_run_id_matches": (
                        found_runs[0]["parentRunId"] == val_res.run_id if found_runs else False
                    ),
                }

                # 4. Verify launchPartitionBackfill + partitionBackfillsOrError BEFORE daemon creates runs
                bf_mutation = """
                mutation Backfill($params: LaunchBackfillParams!) {
                  launchPartitionBackfill(backfillParams: $params) {
                    __typename
                    ... on LaunchBackfillSuccess { backfillId }
                    ... on PythonError { message }
                  }
                }
                """
                bf_tags = [
                    {"key": "action_id", "value": "act-spike-bf-001"},
                    {"key": "incident_id", "value": "inc-spike-002"},
                    {"key": "target_key", "value": "tgt-spike-2026-12-13"},
                ]
                bf_res = _exec_gql(
                    req_ctx,
                    bf_mutation,
                    {
                        "params": {
                            "assetSelection": [{"path": ["spike_orders"]}],
                            "partitionNames": ["2026-12-13"],
                            "tags": bf_tags,
                            "fromFailure": False,
                        }
                    },
                )
                bf_lookup_query = """
                query Backfills {
                  partitionBackfillsOrError(limit: 20) {
                    __typename
                    ... on PartitionBackfills {
                      results { id status tags { key value } partitionNames isAssetBackfill }
                    }
                  }
                }
                """
                bf_list = _exec_gql(req_ctx, bf_lookup_query)["partitionBackfillsOrError"].get("results", [])
                bf_matched = [
                    r
                    for r in bf_list
                    if any(t["key"] == "action_id" and t["value"] == "act-spike-bf-001" for t in r.get("tags", []))
                ]
                bf_child_runs = _exec_gql(
                    req_ctx,
                    find_run_query,
                    {"filter": {"tags": [{"key": "action_id", "value": "act-spike-bf-001"}]}},
                )["runsOrError"].get("results", [])
                results["backfill"] = {
                    "mutation_typename": bf_res["launchPartitionBackfill"]["__typename"],
                    "child_runs_before_daemon": len(bf_child_runs),
                    "found_in_partitionBackfillsOrError_count": len(bf_matched),
                    "backfill_record": bf_matched[0] if bf_matched else None,
                }

        print(json.dumps(results, indent=2, default=str))
        return 0
    finally:
        shutil.rmtree(dagster_home, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
