"""CAPA effectiveness evidence integrity gates."""
import pytest
from fastapi import HTTPException

from app.api.quality import _validate_capa_effectiveness_evidence_links


def test_capa_verification_requires_linked_effectiveness_attachment():
    with pytest.raises(HTTPException) as exc:
        _validate_capa_effectiveness_evidence_links([
            {"link_type": "implementation", "evidence_id": 7, "sha256": "a" * 64},
        ])
    assert exc.value.status_code == 409


def test_capa_verification_accepts_immutable_effectiveness_attachment():
    evidence = {
        "link_id": 3,
        "evidence_id": 7,
        "link_type": "effectiveness",
        "sha256": "a" * 64,
        "filename": "retest-results.pdf",
        "evidence_type": "effectiveness",
    }
    assert _validate_capa_effectiveness_evidence_links([evidence]) == [evidence]


def test_capa_verification_rejects_effectiveness_link_without_integrity_digest():
    with pytest.raises(HTTPException) as exc:
        _validate_capa_effectiveness_evidence_links([
            {"link_type": "effectiveness", "evidence_id": 7, "sha256": "not-a-digest"},
        ])
    assert exc.value.status_code == 409


def test_capa_verification_rejects_missing_evidence_identity():
    with pytest.raises(HTTPException) as exc:
        _validate_capa_effectiveness_evidence_links([
            {"link_type": "effectiveness", "evidence_id": None, "sha256": "a" * 64},
        ])
    assert exc.value.status_code == 409
