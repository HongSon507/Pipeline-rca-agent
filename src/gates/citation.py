"""Pure citation verification gate (Hard Rule #4).

Verifies every citation's evidence_id belongs to the incident AND quote is an exact
substring of evidence.content. If no valid citation survives, forces cause = UNKNOWN.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.domain.models import Cause, Citation, Evidence, Hypothesis


@dataclass(frozen=True)
class CitationGateResult:
    hypothesis: Hypothesis
    valid_citations: tuple[Citation, ...]
    rejected_citations: tuple[Citation, ...]
    downgraded_to_unknown: bool


def validate_citations(
    hypothesis: Hypothesis,
    evidence_by_id: dict[str, Evidence],
) -> CitationGateResult:
    valid: list[Citation] = []
    rejected: list[Citation] = []

    for cit in hypothesis.citations:
        ev = evidence_by_id.get(cit.evidence_id)
        if ev is None or ev.incident_id != hypothesis.incident_id:
            rejected.append(cit)
            continue
        if cit.quote and cit.quote in ev.content:
            valid.append(cit)
        else:
            rejected.append(cit)

    if not valid:
        downgraded = hypothesis.model_copy(
            update={
                "cause": Cause.UNKNOWN,
                "citations": (),
                "confidence": min(hypothesis.confidence, 0.25),
                "missing_evidence": (
                    hypothesis.missing_evidence or "Không có trích dẫn nguyên văn hợp lệ từ bằng chứng của sự cố."
                ),
            }
        )
        return CitationGateResult(
            hypothesis=downgraded,
            valid_citations=(),
            rejected_citations=tuple(rejected),
            downgraded_to_unknown=True,
        )

    cleaned = hypothesis.model_copy(update={"citations": tuple(valid)})
    return CitationGateResult(
        hypothesis=cleaned,
        valid_citations=tuple(valid),
        rejected_citations=tuple(rejected),
        downgraded_to_unknown=False,
    )
