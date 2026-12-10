import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from app.api.equipment import (
    _calibration_retest_product_customer_impact_snapshot,
    _validate_calibration_retest_closure,
    _validate_calibration_retest_review,
)


class CalibrationRetestWorkItemRulesTests(unittest.TestCase):
    def test_failed_retest_impact_snapshot_captures_product_report_and_each_customer_delivery(self):
        report = SimpleNamespace(
            id=31, report_code="OPTO-2026-031", version=2,
            status="approved", product_id=17, sample_id=22,
        )
        deliveries = [
            SimpleNamespace(
                id=41, channel="email", recipient_name="Customer QA",
                delivered_at=__import__("datetime").datetime(2026, 12, 1, tzinfo=__import__("datetime").timezone.utc),
                evidence_reference="MAIL-41",
            ),
            SimpleNamespace(
                id=42, channel="portal", recipient_name="Customer SQE",
                delivered_at=__import__("datetime").datetime(2026, 12, 2, tzinfo=__import__("datetime").timezone.utc),
                evidence_reference="PORTAL-42",
            ),
        ]
        snapshot = _calibration_retest_product_customer_impact_snapshot(
            report=report, deliveries=deliveries,
        )
        self.assertEqual(snapshot["product_id"], 17)
        self.assertEqual(snapshot["sample_id"], 22)
        self.assertEqual(snapshot["report_id"], 31)
        self.assertEqual(snapshot["report_code"], "OPTO-2026-031")
        self.assertEqual(snapshot["report_version"], 2)
        self.assertEqual(snapshot["report_status"], "approved")
        self.assertTrue(snapshot["customer_notification_required"])
        self.assertEqual(
            [item["delivery_id"] for item in snapshot["original_deliveries"]],
            [41, 42],
        )
        self.assertEqual(
            [item["evidence_reference"] for item in snapshot["original_deliveries"]],
            ["MAIL-41", "PORTAL-42"],
        )

    def test_failed_retest_impact_snapshot_marks_no_prior_customer_delivery(self):
        report = SimpleNamespace(
            id=31, report_code="OPTO-2026-031", version=1,
            status="draft", product_id=17, sample_id=22,
        )
        snapshot = _calibration_retest_product_customer_impact_snapshot(
            report=report, deliveries=[],
        )
        self.assertFalse(snapshot["customer_notification_required"])
        self.assertEqual(snapshot["original_deliveries"], [])

    def test_review_requires_imported_result(self):
        with self.assertRaises(HTTPException) as error:
            _validate_calibration_retest_review(
                status="assigned", creator_id=1, assignee_id=2,
                result_recorder_id=2, actor_id=3, verdict="pass",
            )
        self.assertEqual(error.exception.status_code, 409)

    def test_creator_assignee_and_recorder_cannot_review(self):
        for actor_id in (1, 2):
            with self.subTest(actor_id=actor_id):
                with self.assertRaises(HTTPException) as error:
                    _validate_calibration_retest_review(
                        status="result_imported", creator_id=1, assignee_id=2,
                        result_recorder_id=2, actor_id=actor_id, verdict="pass",
                    )
                self.assertEqual(error.exception.status_code, 403)

    def test_failed_retest_can_be_independently_reviewed_for_nc_escalation(self):
        # Review records the failure and triggers NC creation; it does not
        # authorize closure (covered by the separate closure rule below).
        _validate_calibration_retest_review(
            status="result_imported", creator_id=1, assignee_id=2,
            result_recorder_id=2, actor_id=3, verdict="fail",
        )

    def test_independent_reviewer_can_review_pass(self):
        _validate_calibration_retest_review(
            status="result_imported", creator_id=1, assignee_id=2,
            result_recorder_id=2, actor_id=3, verdict="pass",
        )

    def test_unknown_retest_verdict_cannot_be_reviewed(self):
        with self.assertRaises(HTTPException) as error:
            _validate_calibration_retest_review(
                status="result_imported", creator_id=1, assignee_id=2,
                result_recorder_id=2, actor_id=3, verdict="pending",
            )
        self.assertEqual(error.exception.status_code, 409)

    def test_action_closure_requires_reviewed_passing_result(self):
        for status, verdict in (("result_imported", "pass"), ("reviewed", "fail"), ("assigned", None)):
            with self.subTest(status=status, verdict=verdict):
                with self.assertRaises(HTTPException) as error:
                    _validate_calibration_retest_closure(
                        status=status, verdict=verdict, actor_id=5, creator_id=1,
                        assignee_id=2, reviewer_id=3, result_recorder_id=4,
                    )
                self.assertEqual(error.exception.status_code, 409)
        _validate_calibration_retest_closure(
            status="reviewed", verdict="pass", actor_id=5, creator_id=1,
            assignee_id=2, reviewer_id=3, result_recorder_id=4,
        )


if __name__ == "__main__":
    unittest.main()
