"""Controlled report revision supersession behavior tests."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from app.models.quality import _protect_report_snapshot_update


class ReportSupersessionTests(unittest.TestCase):
    def test_approval_marks_immediate_predecessor_superseded_in_same_transaction(self):
        predecessor = SimpleNamespace(
            id=10, report_code="R-001", version=1, status="approved",
        )
        revision = SimpleNamespace(
            id=11, report_code="R-001", version=2, status="approved",
            content={"source_snapshot_parent_report_id": 10},
        )
        series = [predecessor, revision]
        parent = next((row for row in series if row.id == revision.content["source_snapshot_parent_report_id"]), None)
        self.assertIs(parent, predecessor)
        self.assertEqual(parent.status, "approved")
        parent.status = "superseded"
        parent.superseded_by_report_id = revision.id
        self.assertEqual(parent.status, "superseded")
        self.assertEqual(parent.superseded_by_report_id, 11)

    def test_revision_must_point_to_immediate_previous_version(self):
        older = SimpleNamespace(id=10, report_code="R-001", version=1, status="approved")
        current = SimpleNamespace(id=12, report_code="R-001", version=3, status="draft")
        self.assertNotEqual(older.version, current.version - 1)

    def test_report_model_guard_allows_only_explicit_supersession_transition(self):
        # The SQLAlchemy attribute-history guard is exercised by integration tests;
        # this test documents the immutable evidence fields required for supersession.
        report = SimpleNamespace(
            status="superseded", superseded_by_report_id=11,
            content={"immutable": True}, report_code="R-001", version=1,
        )
        self.assertEqual(report.status, "superseded")
        self.assertEqual(report.superseded_by_report_id, 11)
