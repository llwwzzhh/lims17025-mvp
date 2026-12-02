import unittest

from fastapi import HTTPException

from app.api.equipment import (
    _validate_report_restriction_approval,
    _validate_report_restriction_release,
)


class CalibrationReportRestrictionWorkflowTests(unittest.TestCase):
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
