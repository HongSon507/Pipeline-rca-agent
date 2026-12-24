"""Deterministic FakeLLMClient for offline tests, demos, and edge-case routing."""

from __future__ import annotations

import json
from collections.abc import Callable

from src.services.llm import LLMCallRequest, LLMCallResponse


def _find_evidence_line(request: LLMCallRequest, kind: str, keywords: tuple[str, ...]) -> tuple[str, str] | None:
    for ev in request.evidence_blocks:
        if kind and ev.kind.value != kind:
            continue
        for line in ev.content.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            low = stripped.lower()
            if any(kw.lower() in low for kw in keywords):
                return ev.id, stripped[:200]
    return None


def _default_heuristic_response(request: LLMCallRequest) -> dict[str, object]:
    """Deterministic fake classifier mirroring realistic LLM JSON output."""
    if hit := _find_evidence_line(request, "schema", ("renamed", "removed/missing column", "type changed", "+ added column")):
        return {
            "hypotheses": [
                {
                    "rank": 1,
                    "cause": "schema_change",
                    "summary": "Schema nguồn thay đổi so với lần chạy thành công trước đó.",
                    "confidence": 0.91,
                    "citations": [{"evidence_id": hit[0], "quote": hit[1]}],
                    "missing_evidence": "",
                }
            ],
            "request_more_evidence": [],
        }

    if hit := _find_evidence_line(request, "log", ("unknown column", "column", "binder error", "conversion error", "cast")):
        return {
            "hypotheses": [
                {
                    "rank": 1,
                    "cause": "schema_change",
                    "summary": "Lỗi ánh xạ cột hoặc kiểu dữ liệu do thay đổi schema.",
                    "confidence": 0.88,
                    "citations": [{"evidence_id": hit[0], "quote": hit[1]}],
                    "missing_evidence": "",
                }
            ],
            "request_more_evidence": [],
        }

    if hit := _find_evidence_line(request, "log", ("401", "403", "unauthorized", "token expired", "credential")):
        return {
            "hypotheses": [
                {
                    "rank": 1,
                    "cause": "credential",
                    "summary": "Credential hoặc access token đã hết hạn/bị từ chối.",
                    "confidence": 0.93,
                    "citations": [{"evidence_id": hit[0], "quote": hit[1]}],
                    "missing_evidence": "",
                }
            ],
            "request_more_evidence": [],
        }

    if hit := _find_evidence_line(request, "log", ("memoryerror", "out of memory", "oom", "killed")):
        return {
            "hypotheses": [
                {
                    "rank": 1,
                    "cause": "resource_limit",
                    "summary": "Tiến trình vượt giới hạn bộ nhớ (OOM) khi dữ liệu tăng đột biến.",
                    "confidence": 0.90,
                    "citations": [{"evidence_id": hit[0], "quote": hit[1]}],
                    "missing_evidence": "",
                }
            ],
            "request_more_evidence": [],
        }

    if hit := _find_evidence_line(request, "log", ("lock", "could not set lock", "conflicting", "resource contention")):
        return {
            "hypotheses": [
                {
                    "rank": 1,
                    "cause": "resource_contention",
                    "summary": "Xung đột khóa tệp DuckDB do hai run chạy chồng lấn.",
                    "confidence": 0.89,
                    "citations": [{"evidence_id": hit[0], "quote": hit[1]}],
                    "missing_evidence": "",
                }
            ],
            "request_more_evidence": [],
        }

    if hit := _find_evidence_line(request, "log", ("duplicate key", "null violation", "asset check", "not_null", "unique check")):
        return {
            "hypotheses": [
                {
                    "rank": 1,
                    "cause": "data_quality",
                    "summary": "Vi phạm ràng buộc chất lượng dữ liệu (khóa trùng hoặc NULL).",
                    "confidence": 0.90,
                    "citations": [{"evidence_id": hit[0], "quote": hit[1]}],
                    "missing_evidence": "",
                }
            ],
            "request_more_evidence": [],
        }

    if hit := _find_evidence_line(request, "log", ("timeout", "connection reset", "temporarily unavailable", "503")):
        return {
            "hypotheses": [
                {
                    "rank": 1,
                    "cause": "source_unavailable",
                    "summary": "Nguồn dữ liệu tạm thời mất kết nối/timeout.",
                    "confidence": 0.87,
                    "citations": [{"evidence_id": hit[0], "quote": hit[1]}],
                    "missing_evidence": "",
                }
            ],
            "request_more_evidence": [],
        }

    if hit := _find_evidence_line(request, "lineage", ("upstream_failed", "parent incident")):
        return {
            "hypotheses": [
                {
                    "rank": 1,
                    "cause": "upstream_failure",
                    "summary": "Asset thượng nguồn lỗi trước dẫn tới gián đoạn hạ nguồn.",
                    "confidence": 0.86,
                    "citations": [{"evidence_id": hit[0], "quote": hit[1]}],
                    "missing_evidence": "",
                }
            ],
            "request_more_evidence": [],
        }

    if hit := _find_evidence_line(request, "source_probe", ("watermark", "has_partition_data")):
        return {
            "hypotheses": [
                {
                    "rank": 1,
                    "cause": "source_late",
                    "summary": "Dữ liệu partition đến trễ so với lịch SLA.",
                    "confidence": 0.88,
                    "citations": [{"evidence_id": hit[0], "quote": hit[1]}],
                    "missing_evidence": "",
                }
            ],
            "request_more_evidence": [],
        }

    if hit := _find_evidence_line(request, "log", ("division by zero", "zerodivision", "keyerror", "syntaxerror", "code_bug")):
        return {
            "hypotheses": [
                {
                    "rank": 1,
                    "cause": "code_bug",
                    "summary": "Lỗi logic trong mã transform lặp lại với đầu vào bình thường.",
                    "confidence": 0.84,
                    "citations": [{"evidence_id": hit[0], "quote": hit[1]}],
                    "missing_evidence": "",
                }
            ],
            "request_more_evidence": [],
        }

    if request.evidence_blocks:
        ev = request.evidence_blocks[0]
        first_line = next((ln.strip() for ln in ev.content.splitlines() if ln.strip()), "")
        if first_line:
            return {
                "hypotheses": [
                    {
                        "rank": 1,
                        "cause": "unknown",
                        "summary": "Không đủ tín hiệu rõ ràng để phân loại nguyên nhân gốc.",
                        "confidence": 0.35,
                        "citations": [{"evidence_id": ev.id, "quote": first_line[:200]}],
                        "missing_evidence": "Thiếu log chi tiết hoặc kết quả thăm dò nguồn.",
                    }
                ],
                "request_more_evidence": [],
            }

    return {"hypotheses": [], "request_more_evidence": []}


class FakeLLMClient:
    """Scriptable fake LLM for tests and zero-cost local demo."""

    def __init__(
        self,
        *,
        model_name: str = "fake-llm-v1",
        scripted_responses: list[str] | None = None,
        handler: Callable[[LLMCallRequest], dict[str, object]] | None = None,
        cost_per_call: float = 0.002,
    ) -> None:
        self.model_name = model_name
        self._scripted = list(scripted_responses or [])
        self._handler = handler
        self._cost_per_call = cost_per_call
        self.calls: list[LLMCallRequest] = []

    def invoke(self, request: LLMCallRequest) -> LLMCallResponse:
        self.calls.append(request)
        if self._scripted:
            raw = self._scripted.pop(0)
        elif self._handler is not None:
            raw = json.dumps(self._handler(request), ensure_ascii=False)
        else:
            raw = json.dumps(_default_heuristic_response(request), ensure_ascii=False)
        return LLMCallResponse(
            raw_text=raw,
            model=self.model_name,
            prompt_tokens=300,
            completion_tokens=120,
            cost_usd=self._cost_per_call,
        )
