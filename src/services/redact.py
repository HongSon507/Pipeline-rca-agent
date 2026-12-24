"""Secret redaction applied BEFORE storing evidence or sending logs to LLM (Hard Rule #6)."""

from __future__ import annotations

import re

_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # PEM private key blocks
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL), "[REDACTED_PRIVATE_KEY]"),
    # OpenAI / Anthropic / Stripe-like API keys
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"), "[REDACTED_API_KEY]"),
    # GitHub tokens
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    # AWS access keys
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    # Bearer / Basic tokens (with or without Authorization header prefix)
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9\-._~+/]+=*"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)\b(basic\s+)[A-Za-z0-9+/=]{12,}"), r"\1[REDACTED_BASIC]"),
    # JWTs
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b"), "[REDACTED_JWT]"),
    # Any URL with embedded username:password@host credentials
    (
        re.compile(r"(?i)([a-z][a-z0-9+.\-]*://[^:\s/@]+:)([^@\s/]+)(@)"),
        r"\1[REDACTED_PASSWORD]\3",
    ),
    # JSON / quoted keys (allows prefixes and suffixes e.g. "SECRET_KEY": "x", "PRIVATE_KEY": "x")
    (
        re.compile(
            r"(?i)([\"'][\w\-]*(?:password|passwd|secret|private_key|api_key|apikey|access_token|secret_access_key|token)[\w\-]*[\"']\s*:\s*[\"'])([^\"']+)([\"'])"
        ),
        r"\1[REDACTED]\3",
    ),
    # Prefixed/suffixed or plain KEY=VALUE / key: value secrets (e.g. DB_PASSWORD=x, SECRET_KEY=x)
    (
        re.compile(
            r"(?i)\b([\w\-]*(?:password|passwd|secret|private_key|api_key|apikey|access_token|secret_access_key|token)[\w\-]*)\s*([:=])\s*(['\"]?)([^\s,'\";]+)(\3)"
        ),
        r"\1\2\3[REDACTED]\5",
    ),
)


def redact_secrets(text: str) -> str:
    """Replace sensitive credentials, tokens, and URL passwords with safe placeholders."""
    cleaned = text
    for pattern, replacement in _REDACTION_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def truncate_preserving_error(text: str, *, max_chars: int = 8000) -> tuple[str, bool]:
    """Truncate long logs while keeping the first error, stack trace, and neighboring context."""
    if len(text) <= max_chars:
        return text, False

    lines = text.splitlines()
    error_idx = next(
        (
            i
            for i, ln in enumerate(lines)
            if any(marker in ln.lower() for marker in ("error", "exception", "traceback", "oom", "failed"))
        ),
        None,
    )
    if error_idx is None:
        return text[:max_chars] + "\n...[truncated]...", True

    start = max(0, error_idx - 10)
    end = min(len(lines), error_idx + 60)
    excerpt = "\n".join(lines[start:end])
    if len(excerpt) > max_chars:
        excerpt = excerpt[:max_chars]
    header = f"...[truncated {start} leading lines]...\n" if start > 0 else ""
    footer = f"\n...[truncated {len(lines) - end} trailing lines]..." if end < len(lines) else ""
    return f"{header}{excerpt}{footer}", True
