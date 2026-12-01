import unittest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.laboratory_complaints import (
    ComplaintCreate, ComplaintInvestigation, ComplaintResponseReview,
    _check_investigation_assignment, _check_response_review,
    _check_response_dispatch, _check_complaint_closure,
)


class IndependentLaboratoryComplaintTests(unittest.TestCase):
    def test_complaint_text_is_trimmed_and_description_is_required(self):
        item = ComplaintCreate(
            complaint_code=" CMP-001 ", customer_id=2, source="customer",
            subject=" Report concern ", description=" Customer disputes reported CTR result ",
            received_at="2026-11-30T10:00:00Z",
        )
        self.assertEqual(item.complaint_code, "CMP-001")
        self.assertEqual(item.subject, "Report concern")
        with self.assertRaises(ValidationError):
            ComplaintCreate(
                complaint_code="CMP-002", customer_id=2, source="customer",
                subject="x", description="   ", received_at="2026-11-30T10:00:00Z",
            )

    def test_complaint_cannot_link_two_report_types(self):
        with self.assertRaises(ValidationError):
            ComplaintCreate(
                complaint_code="CMP-003", customer_id=2, report_id=1,
                laboratory_report_id=2, source="customer", subject="Report issue",
                description="Customer disputes optocoupler CTR results",
                received_at="2026-11-30T10:00:00Z",
            )

    def test_investigation_only_assigned_person_can_submit_and_not_registrar(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_investigation_assignment(status="investigating", created_by=1, assigned_to=2, actor_id=3)
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(HTTPException) as ctx:
            _check_investigation_assignment(status="investigating", created_by=2, assigned_to=2, actor_id=2)
        self.assertEqual(ctx.exception.status_code, 403)
        _check_investigation_assignment(status="investigating", created_by=1, assigned_to=2, actor_id=2)

    def test_response_review_is_separate_from_registrar_and_investigator(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_response_review(status="response_review", created_by=1, assigned_to=2, actor_id=2)
        self.assertEqual(ctx.exception.status_code, 403)
        _check_response_review(status="response_review", created_by=1, assigned_to=2, actor_id=3)

    def test_response_must_be_approved_before_dispatch(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_response_dispatch(status="response_review")
        self.assertEqual(ctx.exception.status_code, 409)
        _check_response_dispatch(status="response_approved")

    def test_closure_requires_sent_response_and_independent_closer(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_complaint_closure(status="response_approved", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, actor_id=5)
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            _check_complaint_closure(status="response_sent", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, actor_id=2)
        self.assertEqual(ctx.exception.status_code, 403)
        _check_complaint_closure(status="response_sent", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, actor_id=5)


if __name__ == "__main__":
    unittest.main()
