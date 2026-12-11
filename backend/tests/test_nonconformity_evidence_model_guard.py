import pytest
from datetime import datetime, timezone
from types import SimpleNamespace

from app.models.quality import (
    _validate_nonconformity_evidence_insert,
    _validate_capa_evidence_link_insert,
)


class Result:
    def __init__(self, row): self.row = row
    def mappings(self): return self
    def first(self): return self.row


class Connection:
    def __init__(self, row): self.row = row
    def execute(self, *args, **kwargs): return Result(self.row)


def test_nonconformity_evidence_orm_insert_requires_safe_content_addressed_file():
    base = dict(
        nonconformity_id=3, event_id=None, original_filename="root-cause.pdf",
        media_type="application/pdf", size_bytes=2048, sha256="A" * 64,
        storage_key="a" * 32, evidence_type="root_cause",
        description="Original root cause evidence.", uploaded_by=9,
        uploaded_at=datetime.now(timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_nonconformity_evidence_insert(
        None, Connection({"status": "investigating"}), item
    )
    assert item.sha256 == "a" * 64
    for field, value in (
        ("nonconformity_id", True), ("uploaded_by", 0),
        ("original_filename", "../root-cause.pdf"), ("size_bytes", True),
        ("sha256", "bad"), ("storage_key", "../outside"),
        ("evidence_type", "unknown"),
    ):
        with pytest.raises(ValueError):
            _validate_nonconformity_evidence_insert(
                None, Connection({"status": "investigating"}),
                SimpleNamespace(**{**base, field: value}),
            )


def test_nonconformity_evidence_cannot_be_added_to_closed_case():
    item = SimpleNamespace(
        nonconformity_id=3, uploaded_by=9, original_filename="proof.pdf",
        media_type="application/pdf", size_bytes=20, sha256="a" * 64,
        storage_key="b" * 32, evidence_type="investigation",
        description=None, uploaded_at=datetime.now(timezone.utc),
    )
    with pytest.raises(ValueError, match="open case"):
        _validate_nonconformity_evidence_insert(
            None, Connection({"status": "closed"}), item
        )


def test_capa_evidence_link_orm_insert_requires_same_nc_approved_action_and_matching_type():
    base = dict(
        action_id=11, evidence_id=22, link_type="implementation",
        note="Verified implementation evidence.", linked_by=9,
        linked_at=datetime.now(timezone.utc),
    )
    valid = {"nonconformity_id": 3, "status": "approved",
             "evidence_nc_id": 3, "evidence_type": "corrective_action"}
    _validate_capa_evidence_link_insert(None, Connection(valid), SimpleNamespace(**base))
    for row in (
        {**valid, "evidence_nc_id": 4},
        {**valid, "status": "proposed"},
        {**valid, "evidence_type": "root_cause"},
    ):
        with pytest.raises(ValueError):
            _validate_capa_evidence_link_insert(None, Connection(row), SimpleNamespace(**base))
    with pytest.raises(ValueError, match="positive integer"):
        _validate_capa_evidence_link_insert(
            None, Connection(valid), SimpleNamespace(**{**base, "action_id": True})
        )



def test_nonconformity_evidence_event_link_must_match_persisted_upload_event():
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.quality import NonconformityEvidence, _block_append_only_update

    item = NonconformityEvidence(
        id=7, nonconformity_id=3, uploaded_by=9,
        original_filename="proof.pdf", sha256="a" * 64,
    )
    set_committed_value(item, "event_id", None)
    item.event_id = 12

    class Result:
        def mappings(self): return self
        def first(self):
            return {
                "nonconformity_id": 3, "event_type": "evidence_uploaded",
                "actor_id": 9,
                "details": {"evidence_id": 7, "filename": "proof.pdf", "sha256": "b" * 64},
            }
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    with pytest.raises(ValueError, match="append-only"):
        _block_append_only_update(None, Connection(), item)
