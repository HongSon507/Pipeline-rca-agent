"""Pure allowlist gate enforcing policy/environments.yml (Hard Rule #3)."""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.models import EnvironmentRule, EnvironmentsPolicy


@dataclass(frozen=True)
class AllowlistResult:
    allowed: bool
    reason: str
    env_rule: EnvironmentRule | None = None


def check_allowlist(
    *,
    environment: str,
    pipeline: str,
    partitions: list[str],
    policy: EnvironmentsPolicy,
    job_name: str | None = None,
    asset_key: str | None = None,
    parent_run_pipeline: str | None = None,
    parent_run_partition: str | None = None,
) -> AllowlistResult:
    env_rule = policy.environments.get(environment)
    if env_rule is None:
        return AllowlistResult(allowed=False, reason=f"Môi trường '{environment}' không nằm trong allowlist.")

    if pipeline not in env_rule.pipelines:
        return AllowlistResult(
            allowed=False,
            reason=f"Pipeline '{pipeline}' không được phép ở môi trường '{environment}'.",
            env_rule=env_rule,
        )

    if job_name is not None and job_name not in env_rule.jobs:
        return AllowlistResult(
            allowed=False,
            reason=f"Job '{job_name}' không nằm trong allowlist môi trường '{environment}'.",
            env_rule=env_rule,
        )

    if asset_key is not None and asset_key not in env_rule.assets:
        return AllowlistResult(
            allowed=False,
            reason=f"Asset '{asset_key}' không nằm trong allowlist môi trường '{environment}'.",
            env_rule=env_rule,
        )

    if len(partitions) > env_rule.max_partitions:
        return AllowlistResult(
            allowed=False,
            reason=(
                f"Số partition ({len(partitions)}) vượt giới hạn ({env_rule.max_partitions}) "
                f"của môi trường '{environment}'."
            ),
            env_rule=env_rule,
        )

    # Hard Rule #3: verify parent run matches requested pipeline & partition
    if parent_run_pipeline is not None and parent_run_pipeline != pipeline:
        # Allow Dagster job name paired with pipeline naming convention
        normalized_job = pipeline.removesuffix("_pipeline") + "_job"
        if parent_run_pipeline != normalized_job and parent_run_pipeline not in env_rule.jobs:
            return AllowlistResult(
                allowed=False,
                reason=f"Run cha thuộc pipeline '{parent_run_pipeline}', không khớp '{pipeline}'.",
                env_rule=env_rule,
            )

    if parent_run_partition is not None and partitions and parent_run_partition not in partitions:
        return AllowlistResult(
            allowed=False,
            reason=(
                f"Partition của run cha ('{parent_run_partition}') không khớp danh sách "
                f"yêu cầu ({partitions})."
            ),
            env_rule=env_rule,
        )

    return AllowlistResult(allowed=True, reason="ok", env_rule=env_rule)
