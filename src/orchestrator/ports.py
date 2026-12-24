"""Orchestrator Protocols separating read-only observation from write actions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True)
class RunInfo:
    run_id: str
    pipeline_name: str
    status: str  # SUCCESS | FAILURE | STARTED | QUEUED | CANCELED
    partition: str | None = None
    parent_run_id: str | None = None
    code_version: str | None = None
    tags: dict[str, str] = field(default_factory=dict)
    started_at: datetime | None = None
    ended_at: datetime | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class AssetMaterializationInfo:
    asset_key: str
    partition: str | None
    run_id: str
    timestamp: datetime
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class AssetCheckInfo:
    asset_key: str
    check_name: str
    passed: bool
    run_id: str | None = None
    timestamp: datetime | None = None
    detail: str = ""


@dataclass(frozen=True)
class BackfillInfo:
    backfill_id: str
    status: str
    partition_names: tuple[str, ...]
    tags: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RunLogs:
    run_id: str
    raw_text: str
    error_class: str | None = None
    error_message: str | None = None
    stack_trace: str = ""


class OrchestratorReader(Protocol):
    """Read-only interface to Dagster (safe for detectors, collectors, and agents)."""

    def list_recent_runs(self, *, limit: int = 50, since: datetime | None = None) -> list[RunInfo]: ...

    def get_run_info(self, run_id: str) -> RunInfo | None: ...

    def get_run_logs(self, run_id: str) -> RunLogs: ...

    def get_latest_materialization(
        self, asset_key: str, *, partition: str | None = None
    ) -> AssetMaterializationInfo | None: ...

    def get_asset_checks(self, asset_key: str, *, partition: str | None = None) -> list[AssetCheckInfo]: ...

    def get_asset_lineage(self, asset_key: str) -> dict[str, list[str]]: ...

    def find_active_runs_for_target(
        self, *, pipeline: str, partition: str | None = None, target_key: str | None = None
    ) -> list[RunInfo]: ...

    def find_run_by_action_tag(self, action_id: str) -> RunInfo | None: ...

    def find_backfill_by_action_tag(self, action_id: str) -> BackfillInfo | None: ...


class OrchestratorActor(Protocol):
    """Write interface for approved actions ONLY. Never passed to agents."""

    def reexecute_run(
        self,
        *,
        dagster_url: str,
        parent_run_id: str,
        strategy: str,
        tags: dict[str, str],
    ) -> str: ...

    def launch_partition_backfill(
        self,
        *,
        dagster_url: str,
        asset_key: str,
        partition_names: list[str],
        tags: dict[str, str],
    ) -> str: ...
