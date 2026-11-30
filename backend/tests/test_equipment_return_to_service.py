"""Independent return-to-service controls for laboratory equipment."""
import unittest
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from app.api.equipment import _validate_equipment_return_to_service


class EquipmentReturnToServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.valid = dict(
            status="out_of_service",
            calibration_result="pass",
            calibration_valid_until=self.now + timedelta(days=30),
            check_result="pass",
            calibration_recorder_id=11,
            check_performer_id=12,
            maintenance_performer_id=13,
            actor_id=99,
            now=self.now,
        )

    def test_independent_approval_with_current_pass_records(self):
        _validate_equipment_return_to_service(**self.valid)

    def test_cannot_return_without_passing_calibration(self):
        args = {**self.valid, "calibration_result": "fail"}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_cannot_return_with_expired_calibration(self):
        args = {**self.valid, "calibration_valid_until": self.now - timedelta(seconds=1)}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_latest_failed_or_conditional_check_blocks_return(self):
        args = {**self.valid, "check_result": "conditional"}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_calibration_or_check_performer_cannot_approve_return(self):
        args = {**self.valid, "actor_id": 11}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_only_out_of_service_equipment_can_use_return_workflow(self):
        args = {**self.valid, "status": "available"}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
