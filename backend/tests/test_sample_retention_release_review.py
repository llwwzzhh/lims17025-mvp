import unittest
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException

from app.api.core import _validate_retention_release_request, _validate_retention_release_approval, _validate_retention_release_rejection, _locked_sample_aliquot_for_sample_query
from sqlalchemy.dialects import postgresql


class SampleRetentionReleaseReviewTests(unittest.TestCase):
    def test_release_approval_locks_exact_aliquot_for_the_same_sample(self):
        statement = str(_locked_sample_aliquot_for_sample_query(sample_id=5, aliquot_id=9).compile(dialect=postgresql.dialect()))
        self.assertIn("sample_aliquots", statement)
        self.assertIn("sample_id =", statement)
        self.assertIn("id =", statement)
        self.assertIn("FOR UPDATE", statement.upper())

    def setUp(self):
        self.now = datetime.now(timezone.utc)

    def request(self, **overrides):
        values = dict(
            status="active", retention_until=self.now - timedelta(seconds=1),
            now=self.now, created_by=10, approved_by=11, actor_id=12,
        )
        values.update(overrides)
        return _validate_retention_release_request(**values)

    def test_only_expired_active_plan_can_request_release(self):
        self.request()
        with self.assertRaises(HTTPException) as exc:
            self.request(retention_until=self.now + timedelta(days=1))
        self.assertEqual(exc.exception.status_code, 409)
        with self.assertRaises(HTTPException):
            self.request(status="draft")
        with self.assertRaises(HTTPException):
            self.request(status="release_requested")

    def test_naive_database_deadline_is_interpreted_as_utc(self):
        self.request(retention_until=(self.now - timedelta(seconds=1)).replace(tzinfo=None))

    def test_plan_author_and_original_approver_cannot_request_release(self):
        for actor_id in (10, 11):
            with self.subTest(actor_id=actor_id):
                with self.assertRaises(HTTPException) as exc:
                    self.request(actor_id=actor_id)
                self.assertEqual(exc.exception.status_code, 403)

    def test_release_approval_requires_independent_third_person(self):
        values = dict(
            status="release_requested", created_by=10, approved_by=11,
            release_requested_by=12, actor_id=13,
        )
        _validate_retention_release_approval(**values)
        for actor_id in (10, 11, 12):
            with self.subTest(actor_id=actor_id):
                with self.assertRaises(HTTPException) as exc:
                    _validate_retention_release_approval(**{**values, "actor_id": actor_id})
                self.assertEqual(exc.exception.status_code, 403)

    def test_rejection_restores_active_reservation_and_requires_independent_reviewer(self):
        values = dict(
            status="release_requested", created_by=10, approved_by=11,
            release_requested_by=12, actor_id=13,
        )
        _validate_retention_release_rejection(**values)
        for actor_id in (10, 11, 12):
            with self.subTest(actor_id=actor_id):
                with self.assertRaises(HTTPException) as exc:
                    _validate_retention_release_rejection(**{**values, "actor_id": actor_id})
                self.assertEqual(exc.exception.status_code, 403)
        with self.assertRaises(HTTPException) as exc:
            _validate_retention_release_rejection(**{**values, "status": "active"})
        self.assertEqual(exc.exception.status_code, 409)

    def test_only_release_requested_plan_can_be_approved(self):
        with self.assertRaises(HTTPException) as exc:
            _validate_retention_release_approval(
                status="active", created_by=10, approved_by=11,
                release_requested_by=12, actor_id=13,
            )
        self.assertEqual(exc.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
