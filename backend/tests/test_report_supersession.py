"""Controlled report revision supersession behavior tests."""
import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from app.api.quality import _validate_report_revision_approval


def report(report_id, version, status, parent_id=None, code="R-001"):
    return SimpleNamespace(
        id=report_id, report_code=code, version=version, status=status,
        content={"source_snapshot_parent_report_id": parent_id} if parent_id is not None else {},
    )


class ReportSupersessionTests(unittest.TestCase):
    def test_revision_requires_immediate_approved_predecessor(self):
        predecessor = report(10, 1, "approved")
        revision = report(11, 2, "draft", 10)
        self.assertIs(
            _validate_report_revision_approval([predecessor, revision], revision),
            predecessor,
        )

    def test_revision_cannot_supersede_non_latest_predecessor(self):
        predecessor = report(10, 1, "approved")
        revision = report(11, 2, "draft", 10)
        later_draft = report(12, 3, "draft", 11)
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_revision_approval(
                [predecessor, revision, later_draft], revision
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_revision_cannot_supersede_unapproved_or_wrong_version_parent(self):
        unapproved = report(10, 1, "draft")
        revision = report(11, 2, "draft", 10)
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_revision_approval([unapproved, revision], revision)
        self.assertEqual(ctx.exception.status_code, 409)

        wrong_version = report(10, 1, "approved")
        revision_gap = report(11, 3, "draft", 10)
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_revision_approval([wrong_version, revision_gap], revision_gap)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_non_initial_version_without_predecessor_is_rejected(self):
        revision = report(11, 2, "draft")
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_revision_approval([revision], revision)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_initial_report_does_not_supersede_anything(self):
        initial = report(10, 1, "draft")
        self.assertIsNone(_validate_report_revision_approval([initial], initial))

    def test_predecessor_must_belong_to_same_report_series(self):
        predecessor = report(10, 1, "approved", code="R-OTHER")
        revision = report(11, 2, "draft", 10)
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_revision_approval([predecessor, revision], revision)
        self.assertEqual(ctx.exception.status_code, 409)
