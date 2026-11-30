"""Lot quality-hold release authorization rules."""
import unittest

from fastapi import HTTPException

from app.api.semiconductor import LotHoldRequest, LotReleaseRequest, _validate_lot_hold_release


class LotHoldReleaseTests(unittest.TestCase):
    def test_lot_must_be_on_hold(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_lot_hold_release(
                lot_status="tested", hold_nc_id=3, nc_status="closed",
                nc_closed_by=8, actor_id=9, nc_created_by=7,
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_nonconformity_must_be_closed(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_lot_hold_release(
                lot_status="hold", hold_nc_id=3, nc_status="investigating",
                nc_closed_by=None, actor_id=9, nc_created_by=7,
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_creator_cannot_release_own_nonconformity(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_lot_hold_release(
                lot_status="hold", hold_nc_id=3, nc_status="closed",
                nc_closed_by=8, actor_id=7, nc_created_by=7,
            )
        self.assertEqual(ctx.exception.status_code, 403)

    def test_nonconformity_closer_cannot_release_lot(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_lot_hold_release(
                lot_status="hold", hold_nc_id=3, nc_status="closed",
                nc_closed_by=9, actor_id=9, nc_created_by=7,
            )
        self.assertEqual(ctx.exception.status_code, 403)

    def test_hold_request_rejects_whitespace_reason(self):
        with self.assertRaises(ValueError):
            LotHoldRequest(nonconformity_id=1, reason="     ")

    def test_release_request_rejects_whitespace_reason(self):
        with self.assertRaises(ValueError):
            LotReleaseRequest(reason="     ")

    def test_independent_quality_approver_can_release(self):
        _validate_lot_hold_release(
            lot_status="hold", hold_nc_id=3, nc_status="closed",
            nc_closed_by=8, actor_id=9, nc_created_by=7,
        )


if __name__ == "__main__":
    unittest.main()
