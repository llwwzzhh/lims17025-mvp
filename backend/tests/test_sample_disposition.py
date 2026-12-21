import unittest
from datetime import datetime, timezone
from sqlalchemy.orm.attributes import set_committed_value
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.api.core import (
    _validate_sample_disposition_approval, _validate_sample_disposition_completion,
    _validate_sample_disposition_parent_eligibility, _validate_sample_disposition_rejection,
    _validate_no_open_reliability_studies, _validate_no_active_retention_for_disposition,
    _validate_whole_sample_disposition_eligibility, _ensure_no_overlapping_open_disposition,
    _locked_disposition_witness_query,
)
from app.schemas_core import SampleDispositionCreate, SampleDispositionComplete
from app.models.core import SampleDisposition, _guard_sample_disposition_update


class SampleDispositionOverlapQueryTests(unittest.IsolatedAsyncioTestCase):
    def test_disposition_witness_lookup_locks_user_row(self):
        statement = str(_locked_disposition_witness_query(19).compile(dialect=postgresql.dialect()))
        self.assertIn("FROM users", statement)
        self.assertIn("WHERE users.id =", statement)
        self.assertIn("FOR UPDATE", statement.upper())

    async def test_whole_sample_disposition_query_covers_every_open_aliquot_request(self):
        class Result:
            statement = None
            async def scalar(self, query):
                self.statement = str(query.compile(compile_kwargs={"literal_binds": True}))
                return 41
        db = Result()
        with self.assertRaises(HTTPException) as context:
            await _ensure_no_overlapping_open_disposition(db, 5, None)
        self.assertEqual(context.exception.status_code, 409)
        self.assertNotIn("aliquot_id =", db.statement)

    async def test_aliquot_disposition_query_rejects_whole_sample_conflict(self):
        class Result:
            statement = None
            async def scalar(self, query):
                self.statement = str(query.compile(compile_kwargs={"literal_binds": True}))
                return 42
        db = Result()
        with self.assertRaises(HTTPException) as context:
            await _ensure_no_overlapping_open_disposition(db, 5, 9)
        self.assertEqual(context.exception.status_code, 409)
        self.assertIn("aliquot_id IS NULL", db.statement)
        self.assertIn("aliquot_id = 9", db.statement)

    async def test_sibling_aliquot_disposition_can_proceed_without_conflict(self):
        class Result:
            statement = None
            async def scalar(self, query):
                self.statement = str(query.compile(compile_kwargs={"literal_binds": True}))
                return None
        db = Result()
        self.assertIsNone(await _ensure_no_overlapping_open_disposition(db, 5, 10))
        self.assertIn("aliquot_id IS NULL", db.statement)
        self.assertIn("aliquot_id = 10", db.statement)


class SampleDispositionTests(unittest.TestCase):
    def test_boolean_optional_disposition_identifiers_are_rejected(self):
        for field in ("aliquot_id", "witness_user_id"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                SampleDispositionCreate(
                    action="destroy", reason="Approved sample destruction",
                    customer_authorization_reference="Customer authorization REF-001",
                    disposition_method="Controlled destruction procedure",
                    witness_user_id=True if field == "witness_user_id" else 2,
                    aliquot_id=True if field == "aliquot_id" else None,
                )

    def test_active_or_draft_retention_blocks_disposition(self):
        _validate_no_active_retention_for_disposition(False)
        with self.assertRaises(HTTPException) as context:
            _validate_no_active_retention_for_disposition(True)
        self.assertEqual(context.exception.status_code, 409)

    def test_open_reliability_studies_block_sample_return_or_destruction(self):
        for status in ("planned", "in_progress", "paused"):
            with self.subTest(status=status):
                with self.assertRaises(HTTPException) as context:
                    _validate_no_open_reliability_studies([status])
                self.assertEqual(context.exception.status_code, 409)

    def test_completed_or_absent_reliability_studies_allow_disposition_gate(self):
        _validate_no_open_reliability_studies([])
        _validate_no_open_reliability_studies(["completed", "completed"])

    def test_whole_sample_disposition_rechecks_aliquots_and_reliability_at_approval(self):
        _validate_whole_sample_disposition_eligibility(0, 0)
        for aliquots, studies in ((1, 0), (0, 1), (2, 3), (-1, 0), (0, -1)):
            with self.subTest(aliquots=aliquots, studies=studies):
                with self.assertRaises(HTTPException) as context:
                    _validate_whole_sample_disposition_eligibility(aliquots, studies)
                self.assertEqual(context.exception.status_code, 409)
    def test_return_requires_customer_recipient(self):
        with self.assertRaises(ValidationError):
            SampleDispositionCreate(
                action="return_to_customer", reason="Contract completed",
                customer_authorization_reference="Customer email 123",
            )

    def test_destruction_requires_method_and_independent_witness(self):
        with self.assertRaises(ValidationError):
            SampleDispositionCreate(
                action="destroy", reason="Retention period ended",
                customer_authorization_reference="Customer authorization 456",
            )
        payload = SampleDispositionCreate(
            action="destroy", reason="Retention period ended",
            customer_authorization_reference="Customer authorization 456",
            disposition_method="Approved e-waste destruction process",
            witness_user_id=9,
        )
        self.assertEqual(payload.witness_user_id, 9)

    def test_completion_evidence_is_required(self):
        with self.assertRaises(ValidationError):
            SampleDispositionComplete(completion_evidence="  ")

    def test_disposition_requires_sample_still_accepted_and_in_custody(self):
        _validate_sample_disposition_parent_eligibility(receipt_status="accepted", sample_status="received")
        for receipt_status, sample_status in [
            ("pending", "received"), ("rejected", "rejected"),
            ("accepted", "quarantined"), ("accepted", "returned"),
            ("accepted", "destroyed"),
        ]:
            with self.subTest(receipt_status=receipt_status, sample_status=sample_status):
                with self.assertRaises(HTTPException):
                    _validate_sample_disposition_parent_eligibility(
                        receipt_status=receipt_status, sample_status=sample_status,
                    )

    def test_rejection_requires_pending_request_and_independent_reviewer(self):
        _validate_sample_disposition_rejection(status="requested", requested_by=7, actor_id=8)
        with self.assertRaises(HTTPException) as context:
            _validate_sample_disposition_rejection(status="requested", requested_by=7, actor_id=7)
        self.assertEqual(context.exception.status_code, 403)
        for status in ("approved", "completed", "rejected"):
            with self.subTest(status=status):
                with self.assertRaises(HTTPException) as context:
                    _validate_sample_disposition_rejection(status=status, requested_by=7, actor_id=8)
                self.assertEqual(context.exception.status_code, 409)

    def test_disposition_rejection_fields_are_present_and_required_by_api_schema(self):
        from app.schemas_core import SampleDispositionReject
        with self.assertRaises(ValidationError):
            SampleDispositionReject(reason="   ")
        self.assertEqual(SampleDispositionReject(reason=" Customer withdrew authorization ").reason, "Customer withdrew authorization")

    def test_requester_cannot_approve_own_disposition(self):
        with self.assertRaises(HTTPException) as context:
            _validate_sample_disposition_approval(status="requested", requested_by=7, actor_id=7)
        self.assertEqual(context.exception.status_code, 403)

    def test_completion_requires_distinct_requester_approver_completer_and_witness(self):
        with self.assertRaises(HTTPException) as context:
            _validate_sample_disposition_completion(
                status="approved", requested_by=7, approved_by=8,
                actor_id=8, witness_user_id=9,
            )
        self.assertEqual(context.exception.status_code, 403)
        with self.assertRaises(HTTPException) as context:
            _validate_sample_disposition_completion(
                status="approved", requested_by=7, approved_by=8,
                actor_id=9, witness_user_id=9,
            )
        self.assertEqual(context.exception.status_code, 409)
        _validate_sample_disposition_completion(
            status="approved", requested_by=7, approved_by=8,
            actor_id=9, witness_user_id=10,
        )




class SampleDispositionTransitionGuardTests(unittest.TestCase):
    def test_requested_to_rejected_is_a_controlled_transition(self):
        item = SampleDisposition(status="requested", rejected_by=None, rejected_at=None, rejection_reason=None)
        set_committed_value(item, "status", "requested")
        set_committed_value(item, "rejected_by", None)
        set_committed_value(item, "rejected_at", None)
        set_committed_value(item, "rejection_reason", None)
        item.status = "rejected"
        item.rejected_by = 8
        item.rejected_at = datetime.now(timezone.utc)
        item.rejection_reason = "Customer authorization withdrawn"
        _guard_sample_disposition_update(None, None, item)

    def _approved_item(self):
        item = SampleDisposition(
            status="approved", action="destroy", requested_by=7, approved_by=8,
            witness_user_id=10, completed_by=None, completed_at=None,
            completion_evidence=None,
        )
        for field, value in (("status", "approved"), ("action", "destroy"),
                             ("requested_by", 7), ("approved_by", 8),
                             ("witness_user_id", 10), ("completed_by", None),
                             ("completed_at", None), ("completion_evidence", None)):
            set_committed_value(item, field, value)
        return item

    def test_approved_to_completed_requires_full_independent_execution_provenance(self):
        item = self._approved_item()
        item.status = "completed"
        item.completed_by = 9
        item.completed_at = datetime.now(timezone.utc)
        item.completion_evidence = " DESTROY-CERT-001 "
        _guard_sample_disposition_update(None, None, item)
        self.assertEqual(item.completion_evidence, "DESTROY-CERT-001")

        invalid_changes = (
            {"completed_by": 7},
            {"completed_by": 8},
            {"completed_at": datetime(2026, 12, 1, 10, 0, tzinfo=None)},
            {"completion_evidence": "   "},
            {"witness_user_id": 9},
        )
        for changes in invalid_changes:
            with self.subTest(changes=changes):
                item = self._approved_item()
                item.status = "completed"
                item.completed_by = 9
                item.completed_at = datetime.now(timezone.utc)
                item.completion_evidence = "DESTROY-CERT-001"
                for field, value in changes.items():
                    setattr(item, field, value)
                with self.assertRaises(ValueError):
                    _guard_sample_disposition_update(None, None, item)
    def test_rejected_disposition_reason_cannot_be_rewritten(self):
        item = SampleDisposition(status="rejected", rejected_by=8, rejected_at=datetime.now(timezone.utc), rejection_reason="Original reason")
        set_committed_value(item, "status", "rejected")
        set_committed_value(item, "rejected_by", 8)
        set_committed_value(item, "rejected_at", item.rejected_at)
        set_committed_value(item, "rejection_reason", "Original reason")
        item.rejection_reason = "Altered reason"
        with self.assertRaisesRegex(ValueError, "controlled history fields"):
            _guard_sample_disposition_update(None, None, item)


class SampleDispositionDatabaseConstraintTests(unittest.TestCase):
    def test_only_one_open_disposition_per_sample_or_aliquot_is_enforced(self):
        index = next(
            item for item in SampleDisposition.__table__.indexes
            if item.name == "uq_sample_disposition_open_target"
        )
        self.assertTrue(index.unique)
        self.assertEqual(
            str(index.dialect_options["sqlite"]["where"]),
            "status IN ('requested', 'approved')",
        )
        self.assertEqual(
            str(index.dialect_options["postgresql"]["where"]),
            "status IN ('requested', 'approved')",
        )
        self.assertEqual(len(index.expressions), 2)


if __name__ == "__main__":
    unittest.main()
