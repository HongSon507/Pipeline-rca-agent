"""Minimal Dagster 1.13.25 definitions for Step 2 GraphQL spike."""

import json
import os
import time

from dagster import (
    AssetCheckExecutionContext,
    AssetCheckResult,
    AssetExecutionContext,
    Config,
    DailyPartitionsDefinition,
    Definitions,
    MaterializeResult,
    MetadataValue,
    asset,
    asset_check,
    define_asset_job,
)

daily_partitions = DailyPartitionsDefinition(start_date="2026-12-01")


class SpikeAssetConfig(Config):
    fail_mode: str = "none"  # none | value_error | memory_error


@asset(partitions_def=daily_partitions)
def spike_orders(context: AssetExecutionContext, config: SpikeAssetConfig) -> MaterializeResult:
    """Partitioned asset used to test tags, backfills, logs, and metadata via GraphQL."""
    started = time.perf_counter()
    partition = context.partition_key
    mode = config.fail_mode if config.fail_mode != "none" else os.environ.get("SPIKE_FAIL_MODE", "none")

    context.log.info(f"Running spike_orders for partition={partition}, mode={mode}")

    if mode == "value_error":
        raise ValueError(f"Synthetic validation error on partition {partition}")
    if mode == "memory_error":
        raise MemoryError(f"Synthetic OOM allocation failure on partition {partition}")

    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    schema = {"order_id": "VARCHAR", "amount": "DOUBLE", "partition_date": "DATE"}
    return MaterializeResult(
        metadata={
            "row_count": MetadataValue.int(42),
            "watermark": MetadataValue.text(f"{partition}T06:00:00Z"),
            "schema_json": MetadataValue.text(json.dumps(schema, sort_keys=True)),
            "duration_ms": MetadataValue.float(duration_ms),
        }
    )


@asset_check(asset=spike_orders)
def spike_orders_not_empty(context: AssetCheckExecutionContext) -> AssetCheckResult:
    return AssetCheckResult(passed=True, metadata={"checked": MetadataValue.text("ok")})


spike_orders_job = define_asset_job(name="spike_orders_job", selection=[spike_orders])

defs = Definitions(
    assets=[spike_orders],
    asset_checks=[spike_orders_not_empty],
    jobs=[spike_orders_job],
)
