"""Canonical JSON hashing helpers for actions, targets, and immutable evidence."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from src.domain.models import ActionType


def canonical_json(payload: dict[str, Any]) -> str:
    """Serialize a dict deterministically regardless of key insertion order."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compute_evidence_sha256(content: str) -> str:
    return sha256_text(content)


def compute_action_hash(
    *,
    action_id: str,
    incident_id: str,
    analysis_no: int,
    action_type: ActionType | str,
    environment: str,
    pipeline: str,
    params: dict[str, Any],
    parent_run_id: str | None,
    code_version: str | None,
    policy_version: str,
) -> str:
    """Compute SHA-256 over the exact canonical fields defined in docs/SPEC.md Section 2."""
    type_value = action_type.value if isinstance(action_type, ActionType) else str(action_type)
    payload: dict[str, Any] = {
        "action_id": action_id,
        "incident_id": incident_id,
        "analysis_no": analysis_no,
        "type": type_value,
        "environment": environment,
        "pipeline": pipeline,
        "params": params,
        "parent_run_id": parent_run_id,
        "code_version": code_version,
        "policy_version": policy_version,
    }
    return sha256_text(canonical_json(payload))


def compute_target_key(environment: str, pipeline: str, partition: str | None) -> str:
    """Compute deterministic target_key for ActionTarget uniqueness constraint."""
    return sha256_text(
        canonical_json(
            {
                "environment": environment,
                "pipeline": pipeline,
                "partition": partition or "__unpartitioned__",
            }
        )
    )
