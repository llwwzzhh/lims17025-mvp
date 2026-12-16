"""Tests for external accreditation and assessment evidence."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.api.laboratory_external_assessments import (
    ExternalAssessmentCreate,
    _external_assessment_traceability,
)
from app.models.laboratory_external_assessments import (
    _block_external_assessment_mutation,
    _block_external_assessment_link_mutation,
)


def _assessment_payload(**changes):
    payload = {
        "assessment_code": "EXT-ASMT-001",
        "assessment_type": "accreditation",
        "assessing_organization": "Accreditation body",
        "assessment_reference": "ACC-2026-001",
        "assessment_date": datetime(2026, 11, 20, tzinfo=timezone.utc),
        "scope": "Optocoupler final and reliability testing activities",
        "criteria": "ISO/IEC 17025:2017 and applicable accreditation requirements",
        "outcome": "major_findings",
        "summary": "The assessment identified a major traceability issue requiring formal corrective action.",
        "findings": [{
            "finding_code": "F-01",
            "classification": "major_nc",
            "requirement": "ISO/IEC 17025 clause 7.5",
            "objective_evidence": "Several result records were not linked to original exported files.",
            "description": "Raw measurement source traceability was incomplete.",
        }],
    }
    return payload | changes


def test_external_assessment_schema_requires_complete_and_consistent_findings():
    item = ExternalAssessmentCreate(**_assessment_payload())
    assert item.findings[0].finding_code == "F-01"
    assert item.outcome == "major_findings"

    with pytest.raises(ValidationError):
        ExternalAssessmentCreate(**_assessment_payload(
            findings=[_assessment_payload()["findings"][0], _assessment_payload()["findings"][0]]
        ))
    with pytest.raises(ValidationError):
        ExternalAssessmentCreate(**_assessment_payload(outcome="satisfactory"))
    with pytest.raises(ValidationError):
        ExternalAssessmentCreate(**_assessment_payload(outcome="major_findings", findings=[{
            "finding_code": "F-02", "classification": "observation",
            "requirement": "ISO 17025 6.4", "objective_evidence": "Equipment log reviewed.",
            "description": "Equipment log layout could be improved.",
        }]))


def test_external_assessment_schema_rejects_naive_or_future_assessment_dates():
    with pytest.raises(ValidationError):
        ExternalAssessmentCreate(**_assessment_payload(
            assessment_date=datetime(2026, 11, 20)
        ))
    with pytest.raises(ValidationError):
        ExternalAssessmentCreate(**_assessment_payload(
            assessment_date=datetime.now(timezone.utc) + timedelta(days=1)
        ))


def test_external_assessment_finding_traceability_requires_formal_nc_links():
    assessment = SimpleNamespace(
        id=5, assessment_code="EXT-ASMT-005",
        findings=[
            {"finding_code": "F-01", "classification": "major_nc", "description": "Raw data traceability gap"},
            {"finding_code": "F-02", "classification": "observation", "description": "Improve equipment log"},
        ],
    )
    missing = _external_assessment_traceability(assessment, [])
    assert missing["traceability_status"] == "attention_required"
    assert missing["missing_nc_finding_codes"] == ["F-01"]

    link = SimpleNamespace(id=7, finding_code="F-01", nonconformity_id=9)
    linked = _external_assessment_traceability(assessment, [link])
    assert linked["traceability_status"] == "consistent"
    assert linked["items"][0]["nonconformity_id"] == 9
    assert linked["items"][1]["traceability_status"] == "not_required"


def test_external_assessment_records_and_finding_links_are_append_only():
    with pytest.raises(ValueError, match="immutable"):
        _block_external_assessment_mutation(None, None, SimpleNamespace())
    with pytest.raises(ValueError, match="append-only"):
        _block_external_assessment_link_mutation(None, None, SimpleNamespace())


@pytest.mark.asyncio
async def test_external_assessment_register_pagination_returns_stable_metadata():
    from app.api.laboratory_external_assessments import list_external_assessments_paged

    rows = [SimpleNamespace(id=12, assessment_code="EXT-012")]
    class FakeDB:
        async def scalar(self, statement):
            return 5

        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: rows)

    result = await list_external_assessments_paged(
        None, FakeDB(), limit=2, offset=2
    )
    assert result == {
        "items": rows,
        "total": 5,
        "limit": 2,
        "offset": 2,
        "has_more": True,
    }


@pytest.mark.asyncio
async def test_external_assessment_register_pagination_reports_last_page():
    from app.api.laboratory_external_assessments import list_external_assessments_paged

    rows = [SimpleNamespace(id=15, assessment_code="EXT-015")]
    class FakeDB:
        async def scalar(self, statement):
            return 5

        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: rows)

    result = await list_external_assessments_paged(
        None, FakeDB(), limit=2, offset=4
    )
    assert result["items"] == rows
    assert result["has_more"] is False
    assert result["total"] == 5


@pytest.mark.asyncio
async def test_legacy_external_assessment_register_loads_all_bounded_pages():
    from app.api.laboratory_external_assessments import _load_complete_external_assessment_rows

    first = [SimpleNamespace(id=index) for index in range(500)]
    second = [SimpleNamespace(id=500)]
    pages = [first, second]
    calls = []

    class FakeQuery:
        def limit(self, value):
            self.page_size = value
            return self

        def offset(self, value):
            self.page_offset = value
            return self

    class FakeDB:
        async def scalars(self, statement):
            calls.append((statement.page_size, statement.page_offset))
            return SimpleNamespace(all=lambda: pages.pop(0))

    rows = await _load_complete_external_assessment_rows(
        FakeDB(), FakeQuery(), batch_size=500
    )
    assert len(rows) == 501
    assert rows[:500] == first
    assert rows[500:] == second
    assert calls == [(500, 0), (500, 500)]
