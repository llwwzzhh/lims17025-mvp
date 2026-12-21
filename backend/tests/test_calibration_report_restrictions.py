import unittest
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from app.api.equipment import (
    CalibrationReportRestrictionCreate,
    CalibrationReportRestrictionNoticeCreate,
    CalibrationReportRestrictionAcknowledgement,
    _expected_report_action,
    _validate_calibration_report_restriction_action,
    _validate_calibration_report_restriction_approval,
    _validate_calibration_report_action,
    _validate_report_restriction_approval,
    _validate_report_restriction_release,
    _validate_restriction_notice_acknowledgement,
    _validate_restriction_release_customer_notices,
    _validate_restriction_notice_recording,
)


class CalibrationReportRestrictionWorkflowTests(unittest.TestCase):
    def test_report_restriction_can_follow_only_a_reviewed_failed_retest(self):
        _validate_calibration_report_restriction_action(
            action_type="restrict", action_status="planned",
        )
        _validate_calibration_report_restriction_action(
            action_type="retest", action_status="planned", failed_retest=True,
        )
        with self.assertRaises(HTTPException):
            _validate_calibration_report_restriction_action(
                action_type="retest", action_status="planned", failed_retest=False,
            )
        with self.assertRaises(HTTPException):
            _validate_calibration_report_restriction_action(
                action_type="retest", action_status="completed", failed_retest=True,
            )

    def test_independent_approval_accepts_failed_retest_restriction_only_with_failure_evidence(self):
        _validate_calibration_report_restriction_approval(
            action_type="retest", action_status="planned",
            action_report_id=8, restriction_report_id=8,
            report_status="approved", failed_retest=True,
        )
        with self.assertRaises(HTTPException):
            _validate_calibration_report_restriction_approval(
                action_type="retest", action_status="planned",
                action_report_id=8, restriction_report_id=8,
                report_status="approved", failed_retest=False,
            )


    def test_restriction_event_timestamps_require_explicit_timezone(self):
        from pydantic import ValidationError

        with self.assertRaises(ValidationError):
            CalibrationReportRestrictionCreate(
                restriction_scope="Affected optical isolation reports",
                reason="Calibration result requires retrospective review",
                effective_at=datetime(2026, 12, 1, 9, 0),
            )
        with self.assertRaises(ValidationError):
            CalibrationReportRestrictionNoticeCreate(
                original_delivery_id=1, channel="portal",
                sent_at=datetime(2026, 12, 1, 9, 0),
                evidence_reference="PORTAL-TRACE-1",
            )
        with self.assertRaises(ValidationError):
            CalibrationReportRestrictionAcknowledgement(
                acknowledged_by_name="Customer QA",
                acknowledged_at=datetime(2026, 12, 1, 10, 0),
                acknowledgement_reference="ACK-TRACE-1",
            )

        aware = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        CalibrationReportRestrictionCreate(
            restriction_scope="Affected optical isolation reports",
            reason="Calibration result requires retrospective review",
            effective_at=aware,
        )
        CalibrationReportRestrictionNoticeCreate(
            original_delivery_id=1, channel="portal",
            sent_at=aware, evidence_reference="PORTAL-TRACE-1",
        )
        CalibrationReportRestrictionAcknowledgement(
            acknowledged_by_name="Customer QA",
            acknowledged_at=aware,
            acknowledgement_reference="ACK-TRACE-1",
        )

    def test_customer_notice_audit_details_capture_delivery_evidence(self):
        from types import SimpleNamespace
        from app.api.equipment import _calibration_restriction_notice_audit_details

        sent_at = datetime(2026, 12, 6, 9, 30, tzinfo=timezone.utc)
        item = SimpleNamespace(
            restriction_id=3, report_id=4, original_delivery_id=5,
            channel="email", recipient_name="Quality contact",
            recipient_email="qa@example.com", sent_at=sent_at,
            evidence_reference="MAIL-TRACE-77", notes="Recall notice sent",
        )
        details = _calibration_restriction_notice_audit_details(item)
        self.assertEqual(details["original_delivery_id"], 5)
        self.assertEqual(details["recipient_email"], "qa@example.com")
        self.assertEqual(details["sent_at"], sent_at.isoformat())
        self.assertEqual(details["evidence_reference"], "MAIL-TRACE-77")
        self.assertEqual(details["notes"], "Recall notice sent")

    def test_customer_acknowledgement_audit_details_capture_time_and_evidence(self):
        from types import SimpleNamespace
        from app.api.equipment import _calibration_restriction_acknowledgement_audit_details

        acknowledged_at = datetime(2026, 12, 6, 10, 15, tzinfo=timezone.utc)
        item = SimpleNamespace(
            restriction_id=3, acknowledged_by_name="Customer QA",
            acknowledged_at=acknowledged_at,
            acknowledgement_reference="ACK-TRACE-88",
            acknowledgement_recorded_by=12,
        )
        details = _calibration_restriction_acknowledgement_audit_details(
            item, report_id=4
        )
        self.assertEqual(details["report_id"], 4)
        self.assertEqual(details["acknowledged_at"], acknowledged_at.isoformat())
        self.assertEqual(details["acknowledgement_reference"], "ACK-TRACE-88")
        self.assertEqual(details["acknowledgement_recorded_by"], 12)


    def test_assessment_disposition_maps_to_exact_report_action(self):
        expected = {
            "no_impact": "no_action",
            "retest_required": "retest",
            "report_restriction": "restrict",
            "report_revision": "revise",
            "report_withdrawal": "withdraw",
        }
        for disposition, action in expected.items():
            with self.subTest(disposition=disposition):
                self.assertEqual(_expected_report_action(disposition), action)

    def test_report_action_must_match_reviewed_disposition_and_candidate(self):
        _validate_calibration_report_action(
            assessment_status="reviewed", disposition="report_restriction",
            action_type="restrict", report_is_candidate=True, already_exists=False,
        )
        with self.assertRaises(HTTPException) as mismatch:
            _validate_calibration_report_action(
                assessment_status="reviewed", disposition="report_restriction",
                action_type="no_action", report_is_candidate=True, already_exists=False,
            )
        self.assertEqual(mismatch.exception.status_code, 422)
        with self.assertRaises(HTTPException) as not_candidate:
            _validate_calibration_report_action(
                assessment_status="reviewed", disposition="report_restriction",
                action_type="restrict", report_is_candidate=False, already_exists=False,
            )
        self.assertEqual(not_candidate.exception.status_code, 422)

    def test_customer_notice_requires_active_restriction_and_matching_original_delivery(self):
        now = datetime.now(timezone.utc)
        _validate_restriction_notice_recording(
            status="active", report_matches=True, channel="email", recipient_email="qa@example.com",
            sent_at=now - timedelta(minutes=1), now=now, expires_at=now + timedelta(days=1),
        )
        invalid_cases = [
            ({"status": "pending", "report_matches": True, "channel": "portal", "recipient_email": None,
              "sent_at": now, "now": now, "expires_at": now + timedelta(days=1)}, 409),
            ({"status": "active", "report_matches": False, "channel": "portal", "recipient_email": None,
              "sent_at": now, "now": now, "expires_at": now + timedelta(days=1)}, 422),
            ({"status": "active", "report_matches": True, "channel": "email", "recipient_email": None,
              "sent_at": now, "now": now, "expires_at": now + timedelta(days=1)}, 422),
            ({"status": "active", "report_matches": True, "channel": "portal", "recipient_email": None,
              "sent_at": now, "now": now, "expires_at": now - timedelta(seconds=1)}, 409),
            ({"status": "active", "report_matches": True, "channel": "portal", "recipient_email": None,
              "sent_at": now + timedelta(minutes=1), "now": now, "expires_at": now + timedelta(days=1)}, 422),
        ]
        for args, expected_status in invalid_cases:
            with self.subTest(args=args):
                with self.assertRaises(HTTPException) as error:
                    _validate_restriction_notice_recording(**args)
                self.assertEqual(error.exception.status_code, expected_status)

    def test_restriction_cannot_be_released_before_notifying_every_original_recipient(self):
        _validate_restriction_release_customer_notices(
            original_delivery_ids={10, 11}, notified_delivery_ids={10, 11, 11},
        )
        with self.assertRaises(HTTPException) as missing:
            _validate_restriction_release_customer_notices(
                original_delivery_ids={10, 11}, notified_delivery_ids={10},
            )
        self.assertEqual(missing.exception.status_code, 409)

    def test_customer_acknowledgement_must_be_unique_and_after_notice(self):
        now = datetime.now(timezone.utc)
        sent = now - timedelta(days=1)
        _validate_restriction_notice_acknowledgement(
            already_acknowledged=False, sent_at=sent,
            acknowledged_at=now - timedelta(minutes=1), now=now,
        )
        with self.assertRaises(HTTPException) as duplicate:
            _validate_restriction_notice_acknowledgement(
                already_acknowledged=True, sent_at=sent, acknowledged_at=now, now=now,
            )
        self.assertEqual(duplicate.exception.status_code, 409)
        with self.assertRaises(HTTPException) as before_delivery:
            _validate_restriction_notice_acknowledgement(
                already_acknowledged=False, sent_at=sent, acknowledged_at=sent - timedelta(seconds=1), now=now,
            )
        self.assertEqual(before_delivery.exception.status_code, 422)

    def test_calibration_retest_nc_closure_requires_exact_frozen_report_action_coverage(self):
        from app.api.quality import _validate_calibration_retest_report_action_coverage

        _validate_calibration_retest_report_action_coverage([11, 12], [12, 11])
        _validate_calibration_retest_report_action_coverage([], [])
        for frozen, actions in (
            ([11, 12], [11]),
            ([11], []),
            ([11], [11, 12]),
            ([11, 11], [11]),
            ([11], [True]),
            ([0], [0]),
        ):
            with self.subTest(frozen=frozen, actions=actions):
                with self.assertRaises(HTTPException) as error:
                    _validate_calibration_retest_report_action_coverage(frozen, actions)
                self.assertEqual(error.exception.status_code, 409)
                self.assertIn("every frozen affected report exactly once", str(error.exception.detail))

    def test_calibration_retest_nc_closure_requires_every_issued_report_restriction_released(self):
        from app.api.quality import _validate_calibration_retest_report_restrictions

        _validate_calibration_retest_report_restrictions(["released", "released"])
        _validate_calibration_retest_report_restrictions([])
        for statuses in ([None], ["pending"], ["active"], ["released", "pending"]):
            with self.subTest(statuses=statuses):
                with self.assertRaises(HTTPException) as error:
                    _validate_calibration_retest_report_restrictions(list(statuses))
                self.assertEqual(error.exception.status_code, 409)
                self.assertIn("every issued affected report restriction", str(error.exception.detail))

    def test_only_pending_restriction_can_be_approved(self):
        with self.assertRaises(HTTPException) as wrong_status:
            _validate_report_restriction_approval(status="active", created_by=10, actor_id=11)
        self.assertEqual(wrong_status.exception.status_code, 409)

    def test_author_cannot_approve_own_restriction(self):
        with self.assertRaises(HTTPException) as same_actor:
            _validate_report_restriction_approval(status="pending", created_by=10, actor_id=10)
        self.assertEqual(same_actor.exception.status_code, 403)
        _validate_report_restriction_approval(status="pending", created_by=10, actor_id=11)

    def test_only_active_restriction_can_be_released(self):
        with self.assertRaises(HTTPException) as wrong_status:
            _validate_report_restriction_release(
                status="pending", created_by=10, approved_by=11, actor_id=12,
            )
        self.assertEqual(wrong_status.exception.status_code, 409)

    def test_author_and_approver_cannot_release_restriction(self):
        for actor_id in (10, 11):
            with self.subTest(actor_id=actor_id):
                with self.assertRaises(HTTPException) as same_actor:
                    _validate_report_restriction_release(
                        status="active", created_by=10, approved_by=11, actor_id=actor_id,
                    )
                self.assertEqual(same_actor.exception.status_code, 403)
        _validate_report_restriction_release(
            status="active", created_by=10, approved_by=11, actor_id=12,
        )


if __name__ == "__main__":
    unittest.main()
