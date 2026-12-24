from src.domain.policy import load_policies
from src.gates.allowlist import check_allowlist


def test_allowlist_accepts_valid_sandbox_target():
    env_policy = load_policies("policy").environments
    res = check_allowlist(
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        partitions=["2026-12-24"],
        policy=env_policy,
        asset_key="gold_daily_revenue",
        parent_run_pipeline="daily_sales_pipeline",
        parent_run_partition="2026-12-24",
    )
    assert res.allowed


def test_allowlist_blocks_unknown_env_excess_partitions_and_parent_mismatch():
    env_policy = load_policies("policy").environments
    assert not check_allowlist(
        environment="production",
        pipeline="daily_sales_pipeline",
        partitions=["2026-12-24"],
        policy=env_policy,
    ).allowed

    assert not check_allowlist(
        environment="staging",
        pipeline="daily_sales_pipeline",
        partitions=["2026-12-20", "2026-12-21", "2026-12-22", "2026-12-23"],  # staging max=3
        policy=env_policy,
    ).allowed

    assert not check_allowlist(
        environment="sandbox",
        pipeline="daily_sales_pipeline",
        partitions=["2026-12-24"],
        policy=env_policy,
        parent_run_pipeline="completely_different_pipeline",
    ).allowed
