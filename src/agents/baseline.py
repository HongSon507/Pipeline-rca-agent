"""Deterministic rule-based RCA baseline for benchmark comparisons (Step 5)."""

from __future__ import annotations

from src.domain.models import Cause, Citation, Evidence, EvidenceKind


def classify_baseline(evidence_blocks: list[Evidence]) -> tuple[Cause, list[Citation], str]:
    """Classify root cause using simple deterministic keyword rules."""
    rules: tuple[tuple[Cause, tuple[EvidenceKind, ...], tuple[str, ...], str], ...] = (
        (
            Cause.CREDENTIAL,
            (EvidenceKind.LOG,),
            ("401", "403", "unauthorized", "token expired"),
            "Credential/token bị từ chối hoặc hết hạn.",
        ),
        (
            Cause.RESOURCE_LIMIT,
            (EvidenceKind.LOG,),
            ("memoryerror", "out of memory", "oomkilled", "oom"),
            "Lỗi hết bộ nhớ (OOM).",
        ),
        (
            Cause.RESOURCE_CONTENTION,
            (EvidenceKind.LOG,),
            ("could not set lock", "conflicting lock", "lock"),
            "Xung đột khóa tệp do chạy chồng lấn.",
        ),
        (
            Cause.SCHEMA_CHANGE,
            (EvidenceKind.SCHEMA, EvidenceKind.LOG),
            ("missing column", "renamed", "conversion error", "binder error"),
            "Thay đổi schema nguồn.",
        ),
        (
            Cause.DATA_QUALITY,
            (EvidenceKind.LOG,),
            ("duplicate key", "null violation", "asset check failed"),
            "Lỗi chất lượng dữ liệu.",
        ),
        (
            Cause.SOURCE_UNAVAILABLE,
            (EvidenceKind.LOG,),
            ("timed out", "connection reset", "503", "temporarily unavailable"),
            "Nguồn dữ liệu tạm thời mất kết nối.",
        ),
        (
            Cause.UPSTREAM_FAILURE,
            (EvidenceKind.LINEAGE, EvidenceKind.LOG),
            ("upstream_failed", "parent incident"),
            "Asset thượng nguồn lỗi.",
        ),
        (
            Cause.SOURCE_LATE,
            (EvidenceKind.SOURCE_PROBE, EvidenceKind.METRIC),
            ("has_partition_data=false", "has_partition_data=true", "watermark"),
            "Dữ liệu nguồn đến trễ.",
        ),
    )

    for cause, kinds, keywords, summary in rules:
        for ev in evidence_blocks:
            if ev.kind not in kinds:
                continue
            for line in ev.content.splitlines():
                stripped = line.strip()
                if stripped and any(kw in stripped.lower() for kw in keywords):
                    return cause, [Citation(evidence_id=ev.id, quote=stripped[:200])], summary

    return Cause.UNKNOWN, [], "Baseline không khớp quy tắc nào."
