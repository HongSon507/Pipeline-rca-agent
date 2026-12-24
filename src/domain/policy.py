"""Strict YAML policy loader with startup fail-fast validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from src.domain.models import (
    Cause,
    EnvironmentsPolicy,
    ExpectationsPolicy,
    LimitsPolicy,
    PlaybookPolicy,
    PolicyBundle,
)


class PolicyValidationError(RuntimeError):
    """Raised when policy/*.yml files are missing, malformed, or inconsistent."""


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise PolicyValidationError(f"Policy file missing: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise PolicyValidationError(f"Invalid YAML in {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise PolicyValidationError(f"Policy file {path} must contain a top-level mapping")
    return raw


def load_policies(policy_dir: Path | str = "policy") -> PolicyBundle:
    """Load and strictly validate all four policy YAML files."""
    base = Path(policy_dir)
    try:
        environments = EnvironmentsPolicy.model_validate(_read_yaml(base / "environments.yml"))
        limits = LimitsPolicy.model_validate(_read_yaml(base / "limits.yml"))
        playbook = PlaybookPolicy.model_validate(_read_yaml(base / "playbook.yml"))
        expectations = ExpectationsPolicy.model_validate(_read_yaml(base / "expectations.yml"))
    except ValidationError as exc:
        raise PolicyValidationError(f"Policy schema validation failed: {exc}") from exc

    if not environments.environments:
        raise PolicyValidationError("environments.yml must define at least one environment")

    # Cross-file consistency checks
    versions = {
        environments.policy_version,
        limits.policy_version,
        playbook.policy_version,
        expectations.policy_version,
    }
    if len(versions) != 1:
        raise PolicyValidationError(f"policy_version mismatch across policy files: {sorted(versions)}")

    seen_rules: set[tuple[Cause, str]] = set()
    for rule in playbook.rules:
        key = (rule.cause, rule.condition)
        if key in seen_rules:
            raise PolicyValidationError(f"Duplicate playbook rule for ({rule.cause.value}, {rule.condition})")
        seen_rules.add(key)
        if rule.action_type is not None and rule.forbidden_retry:
            raise PolicyValidationError(
                f"Playbook rule ({rule.cause.value}, {rule.condition}) cannot set both action_type and forbidden_retry"
            )

    if (Cause.UNKNOWN, "any") not in seen_rules:
        raise PolicyValidationError("playbook.yml must contain a fallback rule for (unknown, any)")

    for exp in expectations.expectations:
        env_rule = environments.environments.get(exp.environment)
        if env_rule is None:
            raise PolicyValidationError(
                f"expectations.yml references environment '{exp.environment}' not in environments.yml"
            )
        if exp.pipeline not in env_rule.pipelines:
            raise PolicyValidationError(
                f"expectations.yml references pipeline '{exp.pipeline}' not allowed in '{exp.environment}'"
            )

    return PolicyBundle(
        environments=environments,
        limits=limits,
        playbook=playbook,
        expectations=expectations,
    )
