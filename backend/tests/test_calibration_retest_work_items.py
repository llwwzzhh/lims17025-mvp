import unittest

from fastapi import HTTPException

from app.api.equipment import (
    _validate_calibration_retest_closure,
    _validate_calibration_retest_review,
)


class CalibrationRetestWorkItemRulesTests(unittest.TestCase):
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

    def test_failed_retest_cannot_be_accepted_for_closure(self):
        with self.assertRaises(HTTPException) as error:
            _validate_calibration_retest_review(
                status="result_imported", creator_id=1, assignee_id=2,
                result_recorder_id=2, actor_id=3, verdict="fail",
            )
        self.assertEqual(error.exception.status_code, 409)

    def test_independent_reviewer_can_review_pass(self):
        _validate_calibration_retest_review(
            status="result_imported", creator_id=1, assignee_id=2,
            result_recorder_id=2, actor_id=3, verdict="pass",
        )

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
