"""Automatic optocoupler FAIL-to-lot-HOLD quality containment rules."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import HTTPException

from app.api.optocoupler import _apply_automatic_lot_hold


class OptocouplerAutomaticHoldTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.nc = SimpleNamespace(id=31, nc_code="OPTO-NC-00000031", optocoupler_test_record_id=81)

    def test_fail_places_entire_lot_on_hold_and_preserves_previous_status(self):
        lot = SimpleNamespace(
            id=12, lot_number="LOT-2026-001", status="in_testing",
            hold_previous_status=None, hold_reason=None, hold_nc_id=None,
            held_by=None, held_at=None,
        )
        changed = _apply_automatic_lot_hold(
            lot=lot, nonconformity=self.nc, actor_id=7, held_at=self.now,
        )
        self.assertTrue(changed)
        self.assertEqual(lot.status, "hold")
        self.assertEqual(lot.hold_previous_status, "in_testing")
        self.assertEqual(lot.hold_nc_id, 31)
        self.assertEqual(lot.held_by, 7)
        self.assertEqual(lot.held_at, self.now)
        self.assertIn("OPTO-NC-00000031", lot.hold_reason)

    def test_existing_hold_is_not_overwritten_by_later_failure(self):
        lot = SimpleNamespace(
            id=12, lot_number="LOT-2026-001", status="hold",
            hold_previous_status="tested", hold_reason="Original containment",
            hold_nc_id=20, held_by=5, held_at=self.now,
        )
        changed = _apply_automatic_lot_hold(
            lot=lot, nonconformity=self.nc, actor_id=7, held_at=datetime.now(timezone.utc),
        )
        self.assertFalse(changed)
        self.assertEqual(lot.hold_nc_id, 20)
        self.assertEqual(lot.held_by, 5)
        self.assertEqual(lot.hold_reason, "Original containment")

    def test_invalid_lot_state_is_rejected(self):
        lot = SimpleNamespace(
            id=12, lot_number="LOT-2026-001", status="scrapped",
            hold_previous_status=None, hold_reason=None, hold_nc_id=None,
            held_by=None, held_at=None,
        )
        with self.assertRaises(HTTPException) as ctx:
            _apply_automatic_lot_hold(
                lot=lot, nonconformity=self.nc, actor_id=7, held_at=self.now,
            )
        self.assertEqual(ctx.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
