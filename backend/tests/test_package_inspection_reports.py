import unittest
from fastapi import HTTPException

from app.api.semiconductor_quality import (
    PackageInspectionReportCreate,
    _validate_package_report_technical_review,
    _validate_package_report_approval,
    PackageInspectionReportRevisionCreate,
    _validate_package_report_revision,
)


class PackageInspectionReportTests(unittest.TestCase):
    def test_report_code_is_trimmed_and_lot_is_required(self):
        payload = PackageInspectionReportCreate(report_code="  PKG-2026-01  ", lot_id=12)
        self.assertEqual(payload.report_code, "PKG-2026-01")
        with self.assertRaises(Exception):
            PackageInspectionReportCreate(report_code="PKG-2026-01", lot_id=0)

    def test_author_cannot_technically_review_own_report(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_package_report_technical_review(status="draft", created_by=7, actor_id=7)
        self.assertEqual(ctx.exception.status_code, 403)
        _validate_package_report_technical_review(status="draft", created_by=7, actor_id=8)
        with self.assertRaises(HTTPException):
            _validate_package_report_technical_review(status="approved", created_by=7, actor_id=8)

    def test_final_approver_must_be_independent(self):
        for actor in (7, 8):
            with self.subTest(actor=actor), self.assertRaises(HTTPException) as ctx:
                _validate_package_report_approval(
                    status="technical_reviewed", created_by=7,
                    technical_reviewed_by=8, actor_id=actor,
                )
            self.assertEqual(ctx.exception.status_code, 403)
        _validate_package_report_approval(
            status="technical_reviewed", created_by=7,
            technical_reviewed_by=8, actor_id=9,
        )

    def test_approval_requires_technical_review(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_package_report_approval(
                status="draft", created_by=7,
                technical_reviewed_by=None, actor_id=9,
            )
        self.assertEqual(ctx.exception.status_code, 409)


    def test_revision_requires_reason_and_latest_approved_version(self):
        payload = PackageInspectionReportRevisionCreate(revision_reason="  Corrected test condition transcription  ")
        self.assertEqual(payload.revision_reason, "Corrected test condition transcription")
        with self.assertRaises(Exception):
            PackageInspectionReportRevisionCreate(revision_reason="wrong")
        _validate_package_report_revision(status="approved", source_version=2, latest_version=2)
        with self.assertRaises(HTTPException) as pending:
            _validate_package_report_revision(status="draft", source_version=2, latest_version=2)
        self.assertEqual(pending.exception.status_code, 409)
        with self.assertRaises(HTTPException) as superseded:
            _validate_package_report_revision(status="approved", source_version=1, latest_version=2)
        self.assertEqual(superseded.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
