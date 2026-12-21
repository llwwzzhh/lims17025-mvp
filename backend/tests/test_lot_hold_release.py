"""Lot quality-hold release authorization rules."""
import unittest
import pytest

from fastapi import HTTPException

from app.api.semiconductor import LotHoldRequest, LotQualityReleaseRequest, LotReleaseRequest, _validate_lot_hold_release, _validate_lot_quality_release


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

    def test_final_release_requires_tested_lot(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_lot_quality_release(
                lot_status="hold", has_test_data=True, untracked_failure_id=None,
                open_issue_id=None, issue_actors=[], actor_id=99,
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_final_release_requires_all_failures_tracked_and_issues_closed(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_lot_quality_release(
                lot_status="tested", has_test_data=True, untracked_failure_id=18,
                open_issue_id=None, issue_actors=[], actor_id=99,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            _validate_lot_quality_release(
                lot_status="tested", has_test_data=True, untracked_failure_id=None,
                open_issue_id=22, issue_actors=[], actor_id=99,
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_final_release_requires_independent_quality_approver(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_lot_quality_release(
                lot_status="tested", has_test_data=True, untracked_failure_id=None,
                open_issue_id=None, issue_actors=[(7, 8), (9, 10)], actor_id=8,
            )
        self.assertEqual(ctx.exception.status_code, 403)

    def test_independent_approver_can_finally_release_tested_lot(self):
        _validate_lot_quality_release(
            lot_status="tested", has_test_data=True, untracked_failure_id=None,
            open_issue_id=None, issue_actors=[(7, 8)], actor_id=9,
        )

    def test_final_release_request_rejects_whitespace_reason(self):
        with self.assertRaises(ValueError):
            LotQualityReleaseRequest(reason="     ")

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


def test_lot_hold_request_rejects_boolean_nonconformity_identifier():
    from pydantic import ValidationError
    from app.api.semiconductor import LotHoldRequest

    assert LotHoldRequest(nonconformity_id=7, reason="Confirmed quality issue").nonconformity_id == 7
    with pytest.raises(ValidationError):
        LotHoldRequest(nonconformity_id=True, reason="Confirmed quality issue")
