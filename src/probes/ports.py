"""Read-only SourceProbe Protocol for verifying source readiness and schema."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    detail: str = ""
    watermark: str | None = None
    has_partition_data: bool = False
    schema: dict[str, str] = field(default_factory=dict)
    row_count: int | None = None


class SourceProbe(Protocol):
    """Strictly read-only probe against a pipeline's upstream data source."""

    def check_connectivity(self, environment: str, pipeline: str) -> ProbeResult: ...

    def get_watermark(self, environment: str, pipeline: str) -> str | None: ...

    def get_schema(self, environment: str, pipeline: str) -> dict[str, str]: ...

    def has_partition_data(self, environment: str, pipeline: str, partition: str) -> bool: ...
