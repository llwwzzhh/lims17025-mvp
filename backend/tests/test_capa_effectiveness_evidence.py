"""CAPA effectiveness evidence integrity gates."""
import pytest
from fastapi import HTTPException

from app.api.quality import _validate_capa_effectiveness_evidence_links, _validate_capa_evidence_type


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


def test_nc_effectiveness_evidence_must_be_newer_than_latest_reopen():
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from app.api.quality import _validate_nonconformity_effectiveness_evidence

    reopened_at = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    old_evidence = SimpleNamespace(
        id=1, evidence_type="effectiveness", sha256="a" * 64,
        original_filename="old.pdf", size_bytes=100, uploaded_by=4,
        uploaded_at=datetime(2026, 12, 9, 11, tzinfo=timezone.utc),
    )
    new_evidence = SimpleNamespace(
        id=2, evidence_type="effectiveness", sha256="b" * 64,
        original_filename="new.pdf", size_bytes=120, uploaded_by=5,
        uploaded_at=datetime(2026, 12, 9, 13, tzinfo=timezone.utc),
    )
    with pytest.raises(HTTPException) as exc:
        _validate_nonconformity_effectiveness_evidence([old_evidence], after=reopened_at)
    assert exc.value.status_code == 409
    result = _validate_nonconformity_effectiveness_evidence(
        [old_evidence, new_evidence], after=reopened_at
    )
    assert [row["evidence_id"] for row in result] == [2]


def test_capa_verification_rejects_missing_evidence_identity():
    with pytest.raises(HTTPException) as exc:
        _validate_capa_effectiveness_evidence_links([
            {"link_type": "effectiveness", "evidence_id": None, "sha256": "a" * 64},
        ])
    assert exc.value.status_code == 409

@pytest.mark.parametrize("digest", [
    "g" + "a" * 63,
    "a" * 63 + " ",
    "a" * 63 + "G",
])
def test_capa_verification_rejects_malformed_64_character_sha256(digest):
    with pytest.raises(HTTPException) as exc:
        _validate_capa_effectiveness_evidence_links([
            {"link_type": "effectiveness", "evidence_id": 7, "sha256": digest},
        ])
    assert exc.value.status_code == 409


def test_capa_verification_rejects_non_string_sha256():
    with pytest.raises(HTTPException) as exc:
        _validate_capa_effectiveness_evidence_links([
            {"link_type": "effectiveness", "evidence_id": 7, "sha256": 123},
        ])
    assert exc.value.status_code == 409


@pytest.mark.parametrize("link_type,evidence_type", [
    ("root_cause", "root_cause"),
    ("implementation", "corrective_action"),
    ("effectiveness", "effectiveness"),
    ("other", "other"),
])
def test_capa_evidence_link_type_requires_matching_evidence_classification(link_type, evidence_type):
    _validate_capa_evidence_type(link_type=link_type, evidence_type=evidence_type)


@pytest.mark.parametrize("link_type,evidence_type", [
    ("root_cause", "investigation"),
    ("implementation", "effectiveness"),
    ("implementation", "containment"),
    ("effectiveness", "corrective_action"),
    ("other", "investigation"),
])
def test_capa_evidence_link_type_rejects_unrelated_evidence_classification(link_type, evidence_type):
    with pytest.raises(HTTPException) as exc:
        _validate_capa_evidence_type(link_type=link_type, evidence_type=evidence_type)
    assert exc.value.status_code == 422


def test_capa_effectiveness_gate_rejects_non_effectiveness_attachment_even_with_valid_digest():
    with pytest.raises(HTTPException) as exc:
        _validate_capa_effectiveness_evidence_links([
            {
                "link_type": "effectiveness",
                "evidence_id": 8,
                "sha256": "a" * 64,
                "evidence_type": "investigation",
            },
        ])
    assert exc.value.status_code == 409
