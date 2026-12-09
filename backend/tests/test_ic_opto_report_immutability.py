"""Regression tests for IC optocoupler report snapshot immutability."""

import unittest
from datetime import datetime, timezone

from sqlalchemy.orm.attributes import set_committed_value

from app.models.optocoupler import (
    ICOptocouplerReport,
    _block_opto_history_delete,
    _guard_ic_opto_report_update,
)


class ICOptocouplerReportGuardTests(unittest.TestCase):
    def make_report(self):
        report = ICOptocouplerReport(
            id=7, report_code="IC-OPTO-007", version=1, product_id=2,
            lot_id=3, specification_revision="A", status="draft",
            content={"observations": [{"record_id": 11, "value": 3.2}]},
            revision_reason=None, created_by=4,
            technical_reviewed_by=None, technical_reviewed_at=None,
            approved_by=None, approved_at=None,
            created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        for column in report.__table__.columns:
            set_committed_value(report, column.key, getattr(report, column.key))
        return report

    def test_snapshot_identity_and_content_cannot_be_changed(self):
        for field, value in (
            ("report_code", "IC-OPTO-008"),
            ("version", 2),
            ("product_id", 99),
            ("lot_id", 99),
            ("specification_revision", "B"),
            ("supersedes_report_id", 99),
            ("content", {"observations": []}),
            ("created_by", 99),
        ):
            with self.subTest(field=field):
                report = self.make_report()
                setattr(report, field, value)
                with self.assertRaisesRegex(ValueError, "snapshot is immutable"):
                    _guard_ic_opto_report_update(None, None, report)

    def test_review_lifecycle_metadata_can_be_written_by_workflow(self):
        report = self.make_report()
        report.status = "technical_reviewed"
        report.technical_reviewed_by = 5
        report.technical_reviewed_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
        _guard_ic_opto_report_update(None, None, report)

    def test_report_revision_lineage_is_persisted_and_unique(self):
        columns = ICOptocouplerReport.__table__.columns
        self.assertIn("supersedes_report_id", columns)
        unique_columns = {
            tuple(column.name for column in constraint.columns)
            for constraint in ICOptocouplerReport.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("supersedes_report_id",), unique_columns)

    def test_report_history_cannot_be_deleted(self):
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_opto_history_delete(None, None, self.make_report())


if __name__ == "__main__":
    unittest.main()
