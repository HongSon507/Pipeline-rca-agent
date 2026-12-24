from pathlib import Path

import pytest

from src.domain.policy import PolicyValidationError, load_policies


def test_repo_policies_load_cleanly():
    bundle = load_policies("policy")
    assert bundle.limits.max_llm_calls_per_incident == 4
    assert bundle.limits.max_usd_per_incident == 0.25
    assert bundle.limits.max_usd_per_day == 5.0
    assert bundle.limits.llm_temperature == 0.0
    assert "sandbox" in bundle.environments.environments
    assert len(bundle.playbook.rules) >= 10


def test_missing_policy_fails_fast(tmp_path: Path):
    with pytest.raises(PolicyValidationError):
        load_policies(tmp_path)


def test_mismatched_policy_version_fails_fast(tmp_path: Path):
    for name in ("environments.yml", "limits.yml", "playbook.yml", "expectations.yml"):
        content = (Path("policy") / name).read_text(encoding="utf-8")
        if name == "limits.yml":
            content = content.replace("2026-12-25.1", "2099-01-01.0")
        (tmp_path / name).write_text(content, encoding="utf-8")
    with pytest.raises(PolicyValidationError, match="policy_version mismatch"):
        load_policies(tmp_path)
