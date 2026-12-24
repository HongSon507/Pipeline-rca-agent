from datetime import UTC, datetime

from src.domain.hashing import compute_evidence_sha256
from src.domain.models import Cause, Citation, Evidence, EvidenceKind, Hypothesis
from src.gates.citation import validate_citations


def _ev(eid: str, incident_id: str, content: str) -> Evidence:
    return Evidence(
        id=eid,
        incident_id=incident_id,
        kind=EvidenceKind.LOG,
        source_ref="run-1",
        content=content,
        content_sha256=compute_evidence_sha256(content),
        collected_at=datetime.now(UTC),
    )


def _hyp(incident_id: str, citations: tuple[Citation, ...], cause: Cause = Cause.SCHEMA_CHANGE) -> Hypothesis:
    return Hypothesis(
        id="h1",
        incident_id=incident_id,
        analysis_no=1,
        rank=1,
        cause=cause,
        summary="test",
        citations=citations,
        confidence=0.9,
        model="fake",
        prompt_version="v1",
    )


def test_valid_exact_substring_citation_passes():
    ev = _ev("ev-1", "inc-1", "ERROR Binder Error: missing column ['amount']")
    res = validate_citations(_hyp("inc-1", (Citation(evidence_id="ev-1", quote="missing column ['amount']"),)), {"ev-1": ev})
    assert not res.downgraded_to_unknown
    assert len(res.valid_citations) == 1
    assert res.hypothesis.cause == Cause.SCHEMA_CHANGE


def test_fabricated_id_or_cross_incident_or_non_substring_downgrades_to_unknown():
    ev_other = _ev("ev-other", "inc-OTHER", "missing column ['amount']")
    ev_same = _ev("ev-1", "inc-1", "ERROR timeout connecting")
    res = validate_citations(
        _hyp(
            "inc-1",
            (
                Citation(evidence_id="ev-fake", quote="something"),
                Citation(evidence_id="ev-other", quote="missing column"),
                Citation(evidence_id="ev-1", quote="hallucinated text not in log"),
            ),
        ),
        {"ev-1": ev_same, "ev-other": ev_other},
    )
    assert res.downgraded_to_unknown
    assert res.hypothesis.cause == Cause.UNKNOWN
    assert len(res.valid_citations) == 0
    assert len(res.rejected_citations) == 3
