import unittest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.core import (
    _validate_sample_disposition_approval, _validate_sample_disposition_completion,
    _validate_sample_disposition_parent_eligibility, _validate_sample_disposition_rejection,
    _validate_no_open_reliability_studies, _validate_no_active_retention_for_disposition,
)
from app.schemas_core import SampleDispositionCreate, SampleDispositionComplete
from app.models.core import SampleDisposition


class SampleDispositionTests(unittest.TestCase):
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
