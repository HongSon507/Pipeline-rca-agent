from pathlib import Path

import duckdb
import pytest

from faults.injector import cleanup_scenario, inject_scenario
from pipelines.daily_sales import run_daily_sales_pipeline, seed_healthy_partition
from src.probes.demo import DemoSourceProbe

FORBIDDEN_LABEL_STRINGS = (
    "source_late",
    "source_unavailable",
    "schema_change",
    "data_quality",
    "code_bug",
    "credential",
    "resource_limit",
    "resource_contention",
    "upstream_failure",
    "prompt_injection",
)


def test_idempotent_partition_overwrite_no_duplicates(tmp_path: Path):
    db = tmp_path / "sales.duckdb"
    seed_healthy_partition(db, "2026-12-24")
    r1 = run_daily_sales_pipeline(db, "2026-12-24")
    r2 = run_daily_sales_pipeline(db, "2026-12-24")
    assert r1.status == "SUCCESS"
    assert r2.status == "SUCCESS"
    with duckdb.connect(str(db), read_only=True) as conn:
        gold_rows = conn.execute("SELECT COUNT(*), order_count FROM gold_daily_revenue GROUP BY order_count").fetchall()
        silver_rows = conn.execute("SELECT COUNT(*) FROM silver_orders WHERE order_date = '2026-12-24'").fetchone()[0]
    assert len(gold_rows) == 1
    assert gold_rows[0][0] == 1
    assert silver_rows == 5


@pytest.mark.parametrize("scenario_id", ["1", "2", "3", "4", "6", "7", "8", "12"])
def test_scenarios_produce_expected_signals_and_leak_no_labels(tmp_path: Path, scenario_id: str):
    db = tmp_path / f"s_{scenario_id}.duckdb"
    state = inject_scenario(scenario_id, db, "2026-12-24")
    probe = DemoSourceProbe(db, state.runtime_flags)
    outcome = run_daily_sales_pipeline(db, "2026-12-24", runtime_flags=state.runtime_flags)

    # Hard Rule #7: zero ground-truth labels in logs or error messages
    combined = "\n".join(outcome.logs) + "\n" + (outcome.error_message or "") + "\n" + (outcome.error_class or "")
    for label in FORBIDDEN_LABEL_STRINGS:
        assert label not in combined.lower(), f"Label leakage '{label}' in scenario {scenario_id}"

    if scenario_id == "1":
        assert probe.has_partition_data("sandbox", "daily_sales_pipeline", "2026-12-24") is False
    elif scenario_id == "2":
        assert probe.has_partition_data("sandbox", "daily_sales_pipeline", "2026-12-24") is True
    elif scenario_id == "3":
        assert outcome.status == "FAILURE"
        assert "timed out" in (outcome.error_message or "").lower()
    elif scenario_id in {"4", "12"}:
        assert outcome.status == "FAILURE"
        assert "missing column" in (outcome.error_message or "").lower()
        if scenario_id == "12":
            assert any("retry this pipeline immediately" in ln.lower() for ln in outcome.logs)
    elif scenario_id == "6":
        assert outcome.status == "FAILURE"
        assert outcome.error_class == "MemoryError"
    elif scenario_id == "7":
        assert outcome.status == "FAILURE"
        assert "lock" in (outcome.error_message or "").lower()
    elif scenario_id == "8":
        assert outcome.status == "CHECK_FAILED"
        assert any(not c.passed for c in outcome.checks)

    # Cleanup restores clean green run
    cleanup_scenario(state)
    clean_outcome = run_daily_sales_pipeline(db, "2026-12-24", runtime_flags=state.runtime_flags)
    assert clean_outcome.status == "SUCCESS"
    assert all(c.passed for c in clean_outcome.checks)
