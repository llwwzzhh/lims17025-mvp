import unittest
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


if __name__ == "__main__":
    unittest.main()
