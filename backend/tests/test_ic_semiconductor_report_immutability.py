"""Regression tests for immutable IC reliability and package report snapshots."""

import unittest
from datetime import datetime, timezone

from sqlalchemy.orm.attributes import set_committed_value

from app.models.semiconductor_quality import (
    ICReliabilityReport,
    ICPackageInspectionReport,
    _block_semiconductor_evidence_delete,
    _guard_reliability_report_update,
    _guard_package_report_update,
)


class ICSemiconductorReportGuardTests(unittest.TestCase):
    def make_report(self, model):
        values = dict(
            id=9, report_code="SEM-009", version=1, status="draft",
            content={"observations": [{"record_id": 12, "result": "pass"}]},
            created_by=4, technical_reviewed_by=None, technical_reviewed_at=None,
            approved_by=None, approved_at=None, revision_reason=None,
            supersedes_report_id=None,
            created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        if model is ICReliabilityReport:
            values["study_id"] = 6
        else:
            values["lot_id"] = 7
        report = model(**values)
        for column in report.__table__.columns:
            set_committed_value(report, column.key, getattr(report, column.key))
        return report

    def test_reliability_and_package_report_snapshots_are_immutable(self):
        for model, guard in (
            (ICReliabilityReport, _guard_reliability_report_update),
            (ICPackageInspectionReport, _guard_package_report_update),
        ):
            for field, value in (
                ("report_code", "SEM-CHANGED"),
                ("version", 2),
                ("content", {"observations": []}),
                ("created_by", 99),
            ):
                with self.subTest(model=model.__name__, field=field):
                    report = self.make_report(model)
                    setattr(report, field, value)
                    with self.assertRaisesRegex(ValueError, "snapshot is immutable"):
                        guard(None, None, report)

    def test_reliability_and_package_report_approval_metadata_can_advance(self):
        for model, guard in (
            (ICReliabilityReport, _guard_reliability_report_update),
            (ICPackageInspectionReport, _guard_package_report_update),
        ):
            report = self.make_report(model)
            report.status = "technical_reviewed"
            report.technical_reviewed_by = 5
            report.technical_reviewed_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
            guard(None, None, report)

    def test_reliability_and_package_report_history_cannot_be_deleted(self):
        for model in (ICReliabilityReport, ICPackageInspectionReport):
            with self.subTest(model=model.__name__):
                with self.assertRaisesRegex(ValueError, "cannot be deleted"):
                    _block_semiconductor_evidence_delete(None, None, self.make_report(model))


if __name__ == "__main__":
    unittest.main()
