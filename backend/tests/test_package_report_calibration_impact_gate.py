from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
import unittest

from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.api.semiconductor_quality import (
    _lock_package_report_calibration_context,
    _package_report_equipment_ids,
    _validate_package_report_calibration_impact_scope,
)


def _source() -> str:
    path = Path(__file__).resolve().parents[1] / "app" / "api" / "semiconductor_quality.py"
    return path.read_text(encoding="utf-8")


def _route_source(content: str, function_name: str) -> str:
    start = content.index(f"async def {function_name}(")
    end = content.find("\n\n@router.", start)
    return content[start:end if end >= 0 else len(content)]


class PackageReportCalibrationImpactGateTests(unittest.IsolatedAsyncioTestCase):
    def test_equipment_scope_is_sorted_unique_and_rejects_boolean_ids(self):
        report = {"inspections": [
            {"equipment_id": 18}, {"equipment_id": 12},
            {"equipment_id": 18}, {"equipment_id": None},
        ]}
        self.assertEqual(_package_report_equipment_ids(report), [12, 18])
        with self.assertRaises(HTTPException):
            _package_report_equipment_ids({"inspections": [{"equipment_id": True}]})
        with self.assertRaises(HTTPException):
            _package_report_equipment_ids({"inspections": "invalid"})

    def test_pending_or_non_no_impact_assessments_block_package_report(self):
        equipment_ids = [12, 18]
        for assessment in (
            SimpleNamespace(id=3, equipment_id=12, status="pending", disposition=None),
            SimpleNamespace(id=4, equipment_id=18, status="reviewed", disposition="retest_required"),
            SimpleNamespace(id=5, equipment_id=18, status="reviewed", disposition="report_restriction"),
        ):
            with self.subTest(assessment=assessment.id):
                with self.assertRaises(HTTPException) as ctx:
                    _validate_package_report_calibration_impact_scope(
                        equipment_ids=equipment_ids, assessments=[assessment]
                    )
                self.assertEqual(ctx.exception.status_code, 409)

    def test_reviewed_no_impact_and_unrelated_equipment_do_not_block(self):
        _validate_package_report_calibration_impact_scope(
            equipment_ids=[12],
            assessments=[
                SimpleNamespace(id=3, equipment_id=12, status="reviewed", disposition="no_impact"),
                SimpleNamespace(id=4, equipment_id=99, status="pending", disposition=None),
            ],
        )

    async def test_equipment_and_assessment_rows_are_locked_in_stable_order(self):
        report = SimpleNamespace(content={"inspections": [
            {"equipment_id": 18}, {"equipment_id": 12},
        ]})
        equipment_rows = [SimpleNamespace(id=12), SimpleNamespace(id=18)]
        db = SimpleNamespace(scalars=AsyncMock(side_effect=[
            SimpleNamespace(all=lambda: equipment_rows),
            SimpleNamespace(all=lambda: []),
        ]))
        ids = await _lock_package_report_calibration_context(db, report)
        self.assertEqual(ids, [12, 18])
        statements = [
            str(call.args[0].compile(
                dialect=postgresql.dialect(),
                compile_kwargs={"literal_binds": True},
            )).upper()
            for call in db.scalars.await_args_list
        ]
        self.assertIn("ORDER BY EQUIPMENT.ID", statements[0])
        self.assertIn("FOR UPDATE", statements[0])
        self.assertIn("EQUIPMENT_CALIBRATION_IMPACT_ASSESSMENTS.EQUIPMENT_ID IN (12, 18)", statements[1])
        self.assertIn("ORDER BY EQUIPMENT_CALIBRATION_IMPACT_ASSESSMENTS.ID", statements[1])
        self.assertIn("FOR UPDATE", statements[1])

    def test_report_creation_locks_calibration_assessments_after_equipment(self):
        route = _route_source(_source(), "create_package_inspection_report")
        equipment_lock = route.index("select(Equipment).where(Equipment.id == key).with_for_update()")
        assessment_query = route.index("select(EquipmentCalibrationImpactAssessment)")
        assessment_lock = route.index(".with_for_update()", assessment_query)
        validation = route.index("_validate_package_report_calibration_impact_scope(")
        self.assertLess(equipment_lock, assessment_query)
        self.assertLess(assessment_query, assessment_lock)
        self.assertLess(assessment_lock, validation)

    def test_report_workflows_lock_calibration_context_before_report_rows(self):
        content = _source()
        for function_name in (
            "technical_review_package_inspection_report",
            "approve_package_inspection_report",
            "download_package_inspection_report_pdf",
        ):
            route = _route_source(content, function_name)
            quality_context = route.index("_lock_package_report_calibration_context(db, candidate)")
            report_lock = route.index("_locked_quality_report_query(ICPackageInspectionReport, report_id)")
            scope_revalidation = route.index("_package_report_equipment_ids(item.content)")
            self.assertLess(quality_context, report_lock, function_name)
            self.assertLess(report_lock, scope_revalidation, function_name)

    def test_report_revision_locks_calibration_context_before_source_report(self):
        route = _route_source(_source(), "create_package_inspection_report_revision")
        quality_context = route.index("_lock_package_report_calibration_context(db, snapshot)")
        source_lock = route.index("_locked_package_report_for_lot_query(")
        scope_revalidation = route.index("_package_report_equipment_ids(source.content)")
        self.assertLess(quality_context, source_lock)
        self.assertLess(source_lock, scope_revalidation)


if __name__ == "__main__":
    unittest.main()
