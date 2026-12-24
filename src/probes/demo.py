"""Read-only SourceProbe backed by the sample DuckDB warehouse."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import duckdb

from src.probes.ports import ProbeResult


class DemoSourceProbe:
    """Strictly read-only probe for daily_sales_pipeline and orders_etl_pipeline."""

    def __init__(self, db_path: Path | str, state_flags: dict[str, Any] | None = None) -> None:
        self.db_path = Path(db_path)
        self.state_flags = state_flags if state_flags is not None else {}

    def check_connectivity(self, environment: str, pipeline: str) -> ProbeResult:
        if self.state_flags.get("source_unreachable"):
            return ProbeResult(ok=False, detail="source connection timed out")
        if self.state_flags.get("credential_expired"):
            return ProbeResult(ok=False, detail="HTTP 401 Unauthorized")
        return ProbeResult(ok=True, detail=f"probe ok for {environment}/{pipeline}")

    def get_watermark(self, environment: str, pipeline: str) -> str | None:
        if not self.db_path.is_file():
            return None
        with duckdb.connect(str(self.db_path), read_only=True) as conn:
            row = conn.execute("SELECT MAX(updated_at) FROM raw_orders").fetchone()
            return str(row[0]) if row and row[0] is not None else None

    def get_schema(self, environment: str, pipeline: str) -> dict[str, str]:
        if not self.db_path.is_file():
            return {}
        with duckdb.connect(str(self.db_path), read_only=True) as conn:
            rows = conn.execute("DESCRIBE raw_orders").fetchall()
            return {str(r[0]): str(r[1]) for r in rows}

    def has_partition_data(self, environment: str, pipeline: str, partition: str) -> bool:
        if not self.db_path.is_file():
            return False
        with duckdb.connect(str(self.db_path), read_only=True) as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM raw_orders WHERE order_date = CAST(? AS DATE)",
                [partition],
            ).fetchone()
            return bool(row and int(row[0]) > 0)
