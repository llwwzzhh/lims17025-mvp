import unittest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.laboratory_complaints import (
    ComplaintCreate, ComplaintInvestigation, ComplaintResponseReview,
    _check_investigation_assignment, _check_response_review, _check_linked_nonconformities_closed, _check_nonconformity_sample_consistency,
    _check_response_dispatch, _check_complaint_closure, _check_superseded_report_closure, _check_complaint_reopen, ComplaintReopen,
    _check_optocoupler_report_customer, _check_recalled_report_closure,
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

    def test_optocoupler_report_customer_snapshot_must_be_well_formed_and_match(self):
        _check_optocoupler_report_customer(content={"customer": {"id": 2}}, customer_id=2)
        for content in (None, [], {}, {"customer": None}, {"customer": []}, {"customer": {"id": True}}, {"customer": {"id": "2"}}, {"customer": {"id": 3}}):
            with self.subTest(content=content):
                with self.assertRaises(HTTPException) as ctx:
                    _check_optocoupler_report_customer(content=content, customer_id=2)
                self.assertEqual(ctx.exception.status_code, 422)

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

    def test_superseded_report_closure_requires_all_original_recipients_notified(self):
        from types import SimpleNamespace
        deliveries = [SimpleNamespace(id=10, replaces_delivery_id=20), SimpleNamespace(id=11, replaces_delivery_id=21)]
        notices = [SimpleNamespace(original_delivery_id=10, replacement_delivery_id=20, notice_type="superseded")]
        with self.assertRaises(HTTPException) as ctx:
            _check_superseded_report_closure(report_status="superseded", deliveries=deliveries, notices=notices)
        self.assertEqual(ctx.exception.status_code, 409)
        notices.append(SimpleNamespace(original_delivery_id=11, replacement_delivery_id=21, notice_type="superseded"))
        _check_superseded_report_closure(report_status="superseded", deliveries=deliveries, notices=notices)

    def test_superseded_report_closure_requires_exact_replacement_delivery(self):
        from types import SimpleNamespace
        deliveries = [SimpleNamespace(id=10, replaces_delivery_id=20)]
        notices = [SimpleNamespace(original_delivery_id=10, replacement_delivery_id=99, notice_type="superseded")]
        with self.assertRaises(HTTPException) as ctx:
            _check_superseded_report_closure(report_status="superseded", deliveries=deliveries, notices=notices)
        self.assertEqual(ctx.exception.status_code, 409)


    def test_superseded_report_closure_rejects_recall_notice_even_with_matching_delivery(self):
        from types import SimpleNamespace
        deliveries = [SimpleNamespace(id=10, replaces_delivery_id=20)]
        notices = [SimpleNamespace(original_delivery_id=10, replacement_delivery_id=20, notice_type="recalled")]
        with self.assertRaises(HTTPException) as ctx:
            _check_superseded_report_closure(report_status="superseded", deliveries=deliveries, notices=notices)
        self.assertEqual(ctx.exception.status_code, 409)


    def test_reopen_requires_closed_state_and_independent_actor(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_complaint_reopen(status="investigating", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, closed_by=5, actor_id=6)
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            _check_complaint_reopen(status="closed", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, closed_by=5, actor_id=5)
        self.assertEqual(ctx.exception.status_code, 403)
        _check_complaint_reopen(status="closed", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, closed_by=5, actor_id=6)

    def test_reopen_reason_is_mandatory_and_trimmed(self):
        item = ComplaintReopen(reason="  Independent reassessment required after new evidence  ")
        self.assertEqual(item.reason, "Independent reassessment required after new evidence")
        with self.assertRaises(ValidationError):
            ComplaintReopen(reason="  too short  ")

    def test_non_superseded_report_does_not_require_replacement_notice(self):
        _check_superseded_report_closure(report_status="approved", deliveries=[], notices=[])

    def test_complaint_cannot_close_while_linked_nonconformities_are_open(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_linked_nonconformities_closed(["closed", "action_pending"])
        self.assertEqual(ctx.exception.status_code, 409)
        _check_linked_nonconformities_closed(["closed", "closed"])

    def test_linked_nonconformity_must_match_complaint_sample(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_nonconformity_sample_consistency(complaint_sample_id=10, nonconformity_sample_id=11)
        self.assertEqual(ctx.exception.status_code, 422)
        _check_nonconformity_sample_consistency(complaint_sample_id=10, nonconformity_sample_id=10)

    def test_complaint_without_sample_can_link_sampled_nc(self):
        _check_nonconformity_sample_consistency(complaint_sample_id=None, nonconformity_sample_id=10)

    def test_closure_requires_sent_response_and_independent_closer(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_complaint_closure(status="response_approved", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, actor_id=5)
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            _check_complaint_closure(status="response_sent", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, actor_id=2)
        self.assertEqual(ctx.exception.status_code, 403)
        _check_complaint_closure(status="response_sent", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, actor_id=5)




    def test_recalled_report_closure_requires_notice_for_every_original_recipient(self):
        from types import SimpleNamespace

        deliveries = [SimpleNamespace(id=10), SimpleNamespace(id=11)]
        notices = [
            SimpleNamespace(original_delivery_id=10, notice_type="recalled",
                            replacement_report_id=None, replacement_delivery_id=None)
        ]
        with self.assertRaises(HTTPException) as ctx:
            _check_recalled_report_closure(report_status="recalled", deliveries=deliveries, notices=notices)
        self.assertEqual(ctx.exception.status_code, 409)

        notices.append(SimpleNamespace(original_delivery_id=11, notice_type="recalled",
                                       replacement_report_id=None, replacement_delivery_id=None))
        _check_recalled_report_closure(report_status="recalled", deliveries=deliveries, notices=notices)

    def test_recalled_report_closure_rejects_supersession_notice_as_recall_notice(self):
        from types import SimpleNamespace

        deliveries = [SimpleNamespace(id=10)]
        notices = [SimpleNamespace(original_delivery_id=10, notice_type="superseded",
                                   replacement_report_id=20, replacement_delivery_id=30)]
        with self.assertRaises(HTTPException) as ctx:
            _check_recalled_report_closure(report_status="recalled", deliveries=deliveries, notices=notices)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_recalled_report_without_delivery_history_is_not_silently_closed(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_recalled_report_closure(report_status="recalled", deliveries=[], notices=[])
        self.assertEqual(ctx.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
