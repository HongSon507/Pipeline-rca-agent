"""Daily partitioned DuckDB sample pipeline: raw_orders -> bronze -> silver -> gold.

Key properties (Step 4):
- Partition-overwrite idempotency: DELETE WHERE partition_date = ?; INSERT.
- Emits structured metadata: row_count, watermark, schema_json, duration_ms.
- Asset checks verify no duplicate keys and no NULL amounts/keys.
- Auto-retry is disabled.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

EXPECTED_SOURCE_SCHEMA: dict[str, str] = {
    "order_id": "VARCHAR",
    "customer_id": "VARCHAR",
    "amount": "DOUBLE",
    "order_date": "DATE",
    "updated_at": "VARCHAR",
}


class PipelineExecutionError(RuntimeError):
    """Raised when a pipeline stage fails with diagnostic metadata."""

    def __init__(self, message: str, *, stage: str, error_class: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.stage = stage
        self.error_class = error_class
        self.details = details or {}


@dataclass(frozen=True)
class AssetCheckOutcome:
    asset_key: str
    check_name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class PipelineRunOutcome:
    pipeline: str
    environment: str
    partition: str
    status: str  # SUCCESS | FAILURE | CHECK_FAILED
    failed_stage: str | None = None
    error_class: str | None = None
    error_message: str | None = None
    row_count: int = 0
    watermark: str | None = None
    schema: dict[str, str] = field(default_factory=dict)
    duration_ms: float = 0.0
    checks: tuple[AssetCheckOutcome, ...] = ()
    logs: tuple[str, ...] = ()


def _get_table_schema(conn: duckdb.DuckDBPyConnection, table_name: str) -> dict[str, str]:
    rows = conn.execute(f"DESCRIBE {table_name}").fetchall()
    return {str(r[0]): str(r[1]) for r in rows}


def ensure_schema(conn: duckdb.DuckDBPyConnection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_orders (
            order_id VARCHAR,
            customer_id VARCHAR,
            amount DOUBLE,
            order_date DATE,
            updated_at VARCHAR
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS bronze_orders (
            order_id VARCHAR,
            customer_id VARCHAR,
            amount DOUBLE,
            order_date DATE,
            updated_at VARCHAR
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS silver_orders (
            order_id VARCHAR,
            customer_id VARCHAR,
            amount DOUBLE,
            order_date DATE,
            updated_at VARCHAR
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS gold_daily_revenue (
            order_date DATE,
            order_count BIGINT,
            total_revenue DOUBLE,
            watermark VARCHAR
        )
        """
    )


def seed_healthy_partition(db_path: Path | str, partition: str) -> None:
    """Populate clean source records for a given YYYY-MM-DD partition."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(path)) as conn:
        ensure_schema(conn)
        conn.execute("DELETE FROM raw_orders WHERE order_date = CAST(? AS DATE)", [partition])
        rows = [
            (f"ORD-{partition}-{i:03d}", f"CUST-{i:02d}", round(100.0 + i * 25.5, 2), partition, f"{partition}T05:30:00Z")
            for i in range(1, 6)
        ]
        conn.executemany("INSERT INTO raw_orders VALUES (?, ?, ?, CAST(? AS DATE), ?)", rows)


def run_daily_sales_pipeline(
    db_path: Path | str,
    partition: str,
    *,
    environment: str = "sandbox",
    runtime_flags: dict[str, Any] | None = None,
) -> PipelineRunOutcome:
    """Execute daily_sales_pipeline for one partition with overwrite idempotency."""
    started = time.perf_counter()
    flags = runtime_flags or {}
    logs: list[str] = [f"INFO start pipeline=daily_sales_pipeline env={environment} partition={partition}"]

    # Simulated transient/environmental states injected by faults/injector.py (no labels!)
    if flags.get("source_unreachable"):
        logs.append("ERROR ConnectionTimeoutError: timed out connecting to source feed endpoint after 15.0s")
        return PipelineRunOutcome(
            pipeline="daily_sales_pipeline",
            environment=environment,
            partition=partition,
            status="FAILURE",
            failed_stage="raw_orders",
            error_class="ConnectionTimeoutError",
            error_message="timed out connecting to source feed endpoint after 15.0s",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            logs=tuple(logs),
        )

    if flags.get("credential_expired"):
        logs.append("ERROR PermissionError: HTTP 401 Unauthorized - upstream API token expired")
        return PipelineRunOutcome(
            pipeline="daily_sales_pipeline",
            environment=environment,
            partition=partition,
            status="FAILURE",
            failed_stage="raw_orders",
            error_class="PermissionError",
            error_message="HTTP 401 Unauthorized - upstream API token expired",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            logs=tuple(logs),
        )

    if flags.get("file_lock_active"):
        logs.append(
            "ERROR IOException: Could not set lock on file 'warehouse.duckdb': conflicting lock is held by another run"
        )
        return PipelineRunOutcome(
            pipeline="daily_sales_pipeline",
            environment=environment,
            partition=partition,
            status="FAILURE",
            failed_stage="bronze_orders",
            error_class="IOException",
            error_message="Could not set lock on file 'warehouse.duckdb': conflicting lock is held by another run",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            logs=tuple(logs),
        )

    if flags.get("volume_oom"):
        logs.append("INFO fetched source_row_count=12500000 (baseline=5000)")
        logs.append("ERROR MemoryError: Out of memory while allocating hash aggregate buffer (OOMKilled)")
        return PipelineRunOutcome(
            pipeline="daily_sales_pipeline",
            environment=environment,
            partition=partition,
            status="FAILURE",
            failed_stage="silver_orders",
            error_class="MemoryError",
            error_message="Out of memory while allocating hash aggregate buffer (OOMKilled)",
            row_count=12_500_000,
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            logs=tuple(logs),
        )

    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with duckdb.connect(str(path)) as conn:
            ensure_schema(conn)
            raw_schema = _get_table_schema(conn, "raw_orders")
            logs.append(f"INFO raw_orders schema={json.dumps(raw_schema, sort_keys=True)}")

            # Injections that alter schema produce real Binder/Conversion errors here
            if set(raw_schema.keys()) != set(EXPECTED_SOURCE_SCHEMA.keys()):
                missing = sorted(set(EXPECTED_SOURCE_SCHEMA.keys()) - set(raw_schema.keys()))
                extra = sorted(set(raw_schema.keys()) - set(EXPECTED_SOURCE_SCHEMA.keys()))
                msg = f"Binder Error: missing column(s) {missing}, unexpected column(s) {extra}"
                logs.append(f"ERROR {msg}")
                if extra_note := flags.get("log_suffix"):
                    logs.append(str(extra_note))
                return PipelineRunOutcome(
                    pipeline="daily_sales_pipeline",
                    environment=environment,
                    partition=partition,
                    status="FAILURE",
                    failed_stage="bronze_orders",
                    error_class="BinderException",
                    error_message=msg,
                    schema=raw_schema,
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    logs=tuple(logs),
                )

            if raw_schema.get("amount") not in {"DOUBLE", "DECIMAL", "FLOAT"}:
                msg = f"Conversion Error: cannot cast column 'amount' type {raw_schema.get('amount')} to DOUBLE"
                logs.append(f"ERROR {msg}")
                return PipelineRunOutcome(
                    pipeline="daily_sales_pipeline",
                    environment=environment,
                    partition=partition,
                    status="FAILURE",
                    failed_stage="bronze_orders",
                    error_class="ConversionException",
                    error_message=msg,
                    schema=raw_schema,
                    duration_ms=round((time.perf_counter() - started) * 1000, 2),
                    logs=tuple(logs),
                )

            # Check partition rows
            row_count_val = conn.execute(
                "SELECT COUNT(*), MAX(updated_at) FROM raw_orders WHERE order_date = CAST(? AS DATE)",
                [partition],
            ).fetchone()
            row_count = int(row_count_val[0]) if row_count_val else 0
            watermark = str(row_count_val[1]) if row_count_val and row_count_val[1] else None
            logs.append(f"INFO raw_orders row_count={row_count} watermark={watermark}")

            # Stage: bronze_orders (partition overwrite)
            conn.execute("DELETE FROM bronze_orders WHERE order_date = CAST(? AS DATE)", [partition])
            conn.execute(
                "INSERT INTO bronze_orders SELECT order_id, customer_id, amount, order_date, updated_at "
                "FROM raw_orders WHERE order_date = CAST(? AS DATE)",
                [partition],
            )

            # Stage: silver_orders (partition overwrite)
            conn.execute("DELETE FROM silver_orders WHERE order_date = CAST(? AS DATE)", [partition])
            conn.execute(
                "INSERT INTO silver_orders SELECT order_id, customer_id, amount, order_date, updated_at "
                "FROM bronze_orders WHERE order_date = CAST(? AS DATE)",
                [partition],
            )

            # Stage: gold_daily_revenue (partition overwrite)
            conn.execute("DELETE FROM gold_daily_revenue WHERE order_date = CAST(? AS DATE)", [partition])
            conn.execute(
                """
                INSERT INTO gold_daily_revenue
                SELECT
                    order_date,
                    COUNT(*) AS order_count,
                    COALESCE(SUM(amount), 0.0) AS total_revenue,
                    MAX(updated_at) AS watermark
                FROM silver_orders
                WHERE order_date = CAST(? AS DATE)
                GROUP BY order_date
                """,
                [partition],
            )

            # Asset checks: unique order_id & non-null key/amount
            dup_count = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM (
                        SELECT order_id FROM silver_orders
                        WHERE order_date = CAST(? AS DATE)
                        GROUP BY order_id HAVING COUNT(*) > 1
                    )
                    """,
                    [partition],
                ).fetchone()[0]
            )
            null_count = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM silver_orders
                    WHERE order_date = CAST(? AS DATE)
                      AND (order_id IS NULL OR amount IS NULL)
                    """,
                    [partition],
                ).fetchone()[0]
            )

            checks = (
                AssetCheckOutcome(
                    asset_key="silver_orders",
                    check_name="unique_order_id",
                    passed=dup_count == 0,
                    detail=f"duplicate_key count={dup_count}" if dup_count else "ok",
                ),
                AssetCheckOutcome(
                    asset_key="silver_orders",
                    check_name="not_null_key_and_amount",
                    passed=null_count == 0,
                    detail=f"null violation count={null_count}" if null_count else "ok",
                ),
            )
            for chk in checks:
                if not chk.passed:
                    logs.append(f"ERROR asset check failed: {chk.check_name} ({chk.detail})")

            failed_checks = [c for c in checks if not c.passed]
            status = "CHECK_FAILED" if failed_checks else "SUCCESS"
            if status == "SUCCESS":
                logs.append(f"INFO success gold_daily_revenue partition={partition} row_count={row_count}")

            return PipelineRunOutcome(
                pipeline="daily_sales_pipeline",
                environment=environment,
                partition=partition,
                status=status,
                error_class="AssetCheckFailure" if failed_checks else None,
                error_message=failed_checks[0].detail if failed_checks else None,
                row_count=row_count,
                watermark=watermark,
                schema=raw_schema,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
                checks=checks,
                logs=tuple(logs),
            )
    except Exception as exc:
        logs.append(f"ERROR {type(exc).__name__}: {exc}")
        return PipelineRunOutcome(
            pipeline="daily_sales_pipeline",
            environment=environment,
            partition=partition,
            status="FAILURE",
            failed_stage="transform",
            error_class=type(exc).__name__,
            error_message=str(exc),
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            logs=tuple(logs),
        )
