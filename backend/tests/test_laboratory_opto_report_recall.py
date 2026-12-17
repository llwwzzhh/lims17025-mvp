import unittest

from fastapi import HTTPException

from app.api.laboratory_opto_reports import check_report_recall, check_notice_contact


class LaboratoryOptocouplerReportRecallTests(unittest.TestCase):
    def test_only_issued_reports_can_be_recalled(self):
        for status in ("draft", "technical_review", "technically_reviewed", "recalled"):
            with self.subTest(status=status):
                with self.assertRaises(HTTPException) as blocked:
                    check_report_recall(
                        status=status, created_by=1, technical_reviewer_id=2,
                        approver_id=3, actor_id=4, reason="Calibration impact", has_delivery=True,
                    )
                self.assertEqual(blocked.exception.status_code, 409)

    def test_recall_requires_independent_actor(self):
        for actor_id in (1, 2, 3):
            with self.subTest(actor_id=actor_id):
                with self.assertRaises(HTTPException) as blocked:
                    check_report_recall(
                        status="approved", created_by=1, technical_reviewer_id=2,
                        approver_id=3, actor_id=actor_id, reason="Calibration impact", has_delivery=True,
                    )
                self.assertEqual(blocked.exception.status_code, 403)

    def test_recall_requires_a_recorded_customer_delivery(self):
        with self.assertRaises(HTTPException) as blocked:
            check_report_recall(
                status="approved", created_by=1, technical_reviewer_id=2,
                approver_id=3, actor_id=4, reason="Incorrect result issued",
                has_delivery=False,
            )
        self.assertEqual(blocked.exception.status_code, 409)

    def test_recall_reason_must_be_specific(self):
        with self.assertRaises(HTTPException) as blocked:
            check_report_recall(
                status="approved", created_by=1, technical_reviewer_id=2,
                approver_id=3, actor_id=4, reason="bad", has_delivery=True,
            )
        self.assertEqual(blocked.exception.status_code, 422)
        check_report_recall(
            status="approved", created_by=1, technical_reviewer_id=2,
            approver_id=3, actor_id=4, reason="Calibration validity failure", has_delivery=True,
        )

    def test_email_recall_notice_requires_original_recipient_email(self):
        with self.assertRaises(HTTPException) as blocked:
            check_notice_contact(channel="email", recipient_email=None)
        self.assertEqual(blocked.exception.status_code, 422)
        check_notice_contact(channel="portal", recipient_email=None)
        check_notice_contact(channel="email", recipient_email="customer@example.com")


if __name__ == "__main__":
    unittest.main()


def test_report_notice_follow_up_events_support_paging_and_legacy_route():
    from app.api.laboratory_opto_reports import router

    paths = {route.path for route in router.routes}
    assert "/api/laboratory/optocoupler-tests/reports/notices/{notice_id}/follow-up-events" in paths
    assert "/api/laboratory/optocoupler-tests/reports/notices/{notice_id}/follow-up-events/paged" in paths
