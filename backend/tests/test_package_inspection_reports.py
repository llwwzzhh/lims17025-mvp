import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from fastapi import HTTPException

from app.api.semiconductor_quality import (
    PackageInspectionReportCreate,
    _validate_package_report_technical_review,
    _validate_package_report_approval,
    PackageInspectionReportRevisionCreate,
    _validate_package_report_revision,
    _validate_package_report_sources,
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


    def _package_report_source_fixture(self):
        profile = SimpleNamespace(
            id=3, approved_by=8, approved_at=datetime.now(timezone.utc),
            package_type="SOP-4", inspection_items=[{"name": "lead coplanarity", "code": "LEAD-COP"}],
        )
        method = SimpleNamespace(document_code="WI-PKG-01")
        equipment = SimpleNamespace(equipment_code="MICROSCOPE-01")
        inspection = SimpleNamespace(
            id=11, profile_id=3, package_type="SOP-4",
            inspection_item="LEAD-COP", method_document_id=5,
            method_version="A", equipment_id=7,
        )
        return {
            "product": SimpleNamespace(id=1),
            "profiles": {3: profile}, "methods": {5: method},
            "equipment": {7: equipment}, "inspections": [inspection],
        }

    def test_report_snapshot_requires_existing_product_and_approved_profile(self):
        data = self._package_report_source_fixture()
        data["product"] = None
        with self.assertRaises(HTTPException) as missing_product:
            _validate_package_report_sources(**data)
        self.assertEqual(missing_product.exception.status_code, 409)

        data = self._package_report_source_fixture()
        data["profiles"][3].approved_by = None
        with self.assertRaises(HTTPException) as unapproved:
            _validate_package_report_sources(**data)
        self.assertEqual(unapproved.exception.status_code, 409)

    def test_report_snapshot_requires_profile_item_and_matching_package_type(self):
        data = self._package_report_source_fixture()
        data["inspections"][0].package_type = "DIP"
        with self.assertRaises(HTTPException) as mismatch:
            _validate_package_report_sources(**data)
        self.assertEqual(mismatch.exception.status_code, 409)

        data = self._package_report_source_fixture()
        data["inspections"][0].inspection_item = "uncontrolled item"
        with self.assertRaises(HTTPException) as absent_item:
            _validate_package_report_sources(**data)
        self.assertEqual(absent_item.exception.status_code, 409)

    def test_report_snapshot_requires_method_and_equipment_source_records(self):
        data = self._package_report_source_fixture()
        data["methods"] = {}
        with self.assertRaises(HTTPException) as missing_method:
            _validate_package_report_sources(**data)
        self.assertEqual(missing_method.exception.status_code, 409)

        data = self._package_report_source_fixture()
        data["equipment"] = {}
        with self.assertRaises(HTTPException) as missing_equipment:
            _validate_package_report_sources(**data)
        self.assertEqual(missing_equipment.exception.status_code, 409)

    def test_report_snapshot_accepts_complete_historical_source_links(self):
        _validate_package_report_sources(**self._package_report_source_fixture())



if __name__ == "__main__":
    unittest.main()
