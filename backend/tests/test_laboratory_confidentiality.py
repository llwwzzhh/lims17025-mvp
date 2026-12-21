import unittest
import pytest
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException

from app.api.laboratory_confidentiality import (
    ConfidentialityRecordCreate,
    _validate_confidentiality_approval,
    _validate_confidentiality_review_period,
)


class LaboratoryConfidentialityTests(unittest.TestCase):
    def test_authorized_disclosure_requires_purpose_or_legal_basis(self):
        now = datetime.now(timezone.utc)
        with self.assertRaises(Exception):
            ConfidentialityRecordCreate(
                record_code="CONF-001", record_type="authorized_disclosure",
                subject_name="External authority", information_scope="Test report",
                evidence_reference="approval memo", effective_at=now,
            )
        payload = ConfidentialityRecordCreate(
            record_code=" CONF-002 ", record_type="authorized_disclosure",
            subject_name=" External authority ", information_scope=" Report Q-01 ",
            purpose_or_legal_basis=" Statutory request ",
            evidence_reference=" AUTH-2026-01 ", effective_at=now,
            expires_at=now + timedelta(days=10),
        )
        self.assertEqual(payload.record_code, "CONF-002")
        self.assertEqual(payload.evidence_reference, "AUTH-2026-01")

    def test_expiry_must_follow_effective_date(self):
        now = datetime.now(timezone.utc)
        with self.assertRaises(Exception):
            ConfidentialityRecordCreate(
                record_code="CONF-003", record_type="personnel_undertaking",
                subject_name="Lab analyst", information_scope="Customer and test data",
                evidence_reference="Signed undertaking", effective_at=now,
                expires_at=now,
            )

    def test_record_creator_cannot_approve_own_record(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_confidentiality_approval(status="draft", created_by=5, actor_id=5)
        self.assertEqual(ctx.exception.status_code, 403)
        _validate_confidentiality_approval(status="draft", created_by=5, actor_id=6)

    def test_expired_confidentiality_record_cannot_be_approved(self):
        now = datetime.now(timezone.utc)
        with self.assertRaises(HTTPException) as ctx:
            _validate_confidentiality_review_period(decision="approved", effective_at=now - timedelta(days=30), expires_at=now - timedelta(seconds=1), now=now)
        self.assertEqual(ctx.exception.status_code, 409)
        _validate_confidentiality_review_period(decision="rejected", effective_at=now - timedelta(days=30), expires_at=now - timedelta(seconds=1), now=now)
        _validate_confidentiality_review_period(decision="approved", effective_at=now, expires_at=now + timedelta(days=1), now=now)

    def test_only_draft_can_be_reviewed(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_confidentiality_approval(status="approved", created_by=5, actor_id=6)
        self.assertEqual(ctx.exception.status_code, 409)



    def test_confidentiality_record_rejects_naive_effective_and_expiry_timestamps(self):
        base = dict(
            record_code="CONF-TZ", record_type="personnel_undertaking",
            subject_name="Lab analyst", information_scope="Customer and test data",
            evidence_reference="Signed undertaking",
        )
        with self.assertRaises(Exception):
            ConfidentialityRecordCreate(**base, effective_at=datetime(2026, 12, 9))
        with self.assertRaises(Exception):
            ConfidentialityRecordCreate(
                **base, effective_at=datetime(2026, 12, 9, tzinfo=timezone.utc),
                expires_at=datetime(2027, 1, 1),
            )

    def test_confidentiality_review_rejects_naive_timestamps_and_invalid_period(self):
        now = datetime(2026, 12, 9, tzinfo=timezone.utc)
        with self.assertRaises(HTTPException) as naive:
            _validate_confidentiality_review_period(
                decision="approved", effective_at=now, expires_at=None,
                now=datetime(2026, 12, 9),
            )
        self.assertEqual(naive.exception.status_code, 422)
        with self.assertRaises(HTTPException) as invalid:
            _validate_confidentiality_review_period(
                decision="approved", effective_at=now,
                expires_at=now - timedelta(seconds=1), now=now,
            )
        self.assertEqual(invalid.exception.status_code, 422)



class ConfidentialityRecordLifecycleGuardTests(unittest.TestCase):
    def _record(self, status="draft"):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.laboratory_governance import LaboratoryConfidentialityRecord
        item = LaboratoryConfidentialityRecord(
            id=1, record_code="CONF-001", record_type="personnel_undertaking",
            subject_name="Analyst", subject_reference=None, information_scope="Customer data",
            purpose_or_legal_basis=None, evidence_reference="signed.pdf",
            effective_at=datetime(2026, 12, 1, tzinfo=timezone.utc), expires_at=None,
            status=status, created_by=10, approved_by=None, approved_at=None,
            review_notes=None, created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        for attribute in item.__mapper__.column_attrs:
            set_committed_value(item, attribute.key, getattr(item, attribute.key))
        return item

    def test_confidentiality_content_and_evidence_cannot_be_changed(self):
        from app.models.laboratory_governance import _guard_confidentiality_record_update
        item = self._record()
        item.information_scope = "Changed scope"
        with self.assertRaisesRegex(ValueError, "immutable"):
            _guard_confidentiality_record_update(None, None, item)
        item = self._record()
        item.evidence_reference = "replacement.pdf"
        with self.assertRaisesRegex(ValueError, "immutable"):
            _guard_confidentiality_record_update(None, None, item)

    def test_confidentiality_review_is_one_way_and_requires_provenance(self):
        from app.models.laboratory_governance import _guard_confidentiality_record_update
        item = self._record()
        item.status = "approved"
        item.approved_by = 20
        item.approved_at = datetime(2026, 12, 9, tzinfo=timezone.utc)
        item.review_notes = "Independently reviewed"
        _guard_confidentiality_record_update(None, None, item)
        item = self._record("approved")
        item.status = "rejected"
        item.review_notes = "Attempted overwrite"
        with self.assertRaisesRegex(ValueError, "final"):
            _guard_confidentiality_record_update(None, None, item)
        item = self._record()
        item.status = "approved"
        item.review_notes = "Review attempted without reviewer provenance"
        with self.assertRaisesRegex(ValueError, "requires reviewer"):
            _guard_confidentiality_record_update(None, None, item)

    def test_confidentiality_records_cannot_be_deleted(self):
        from app.models.laboratory_governance import _block_confidentiality_record_delete
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_confidentiality_record_delete(None, None, self._record("approved"))


if __name__ == "__main__":
    unittest.main()



def test_confidentiality_record_orm_insert_requires_draft_and_valid_provenance():
    from types import SimpleNamespace
    from app.models.laboratory_governance import _validate_confidentiality_record_insert

    class Connection: pass
    base = dict(
        created_by=3, record_code="CONF-ORM-001", record_type="authorized_disclosure",
        subject_name="Regulatory authority", information_scope="Optocoupler test report",
        purpose_or_legal_basis="Statutory request", evidence_reference="AUTH-REQ-001",
        effective_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc), status=None,
        approved_by=None, approved_at=None, review_notes=None,
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    payload = SimpleNamespace(**base)
    _validate_confidentiality_record_insert(None, Connection(), payload)
    assert payload.status == "draft"
    for field, value in (
        ("created_by", True), ("record_type", "unknown"), ("status", "approved"),
        ("purpose_or_legal_basis", " "), ("effective_at", datetime(2026, 12, 1)),
        ("expires_at", datetime(2026, 11, 1, tzinfo=timezone.utc)),
        ("approved_by", 8),
    ):
        with pytest.raises(ValueError):
            _validate_confidentiality_record_insert(
                None, Connection(), SimpleNamespace(**{**base, field: value})
            )


def test_confidentiality_approval_orm_requires_independent_actor_and_aware_timestamp():
    from app.models.laboratory_governance import _guard_confidentiality_record_update
    item = ConfidentialityRecordLifecycleGuardTests()._record()
    item.status = "approved"
    item.approved_by = item.created_by
    item.approved_at = datetime(2026, 12, 9, tzinfo=timezone.utc)
    item.review_notes = "Reviewed"
    with pytest.raises(ValueError, match="reviewer independence"):
        _guard_confidentiality_record_update(None, None, item)


def test_confidentiality_records_paged_query_filters_status_and_has_no_fixed_cap():
    from sqlalchemy.dialects import postgresql
    from app.api.laboratory_confidentiality import _confidentiality_records_base_query
    sql = str(_confidentiality_records_base_query("approved").compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
    )).lower()
    assert "laboratory_confidentiality_records.status = 'approved'" in sql
    assert "order by" not in sql
    assert "limit" not in sql
    assert "offset" not in sql
