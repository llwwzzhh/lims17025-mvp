from pathlib import Path
from types import SimpleNamespace
import unittest

from fastapi import HTTPException

from app.api.semiconductor_quality import _validate_ic_equipment_calibration_impact


def _source() -> str:
    path = Path(__file__).resolve().parents[1] / "app" / "api" / "semiconductor_quality.py"
    return path.read_text(encoding="utf-8")


def _route(content: str, function_name: str) -> str:
    start = content.index(f"async def {function_name}(")
    end = content.find("\n\n@router.", start)
    return content[start:end if end >= 0 else len(content)]


class ICEquipmentCalibrationImpactGateTests(unittest.TestCase):
    def test_pending_and_adverse_reviewed_assessments_block_ic_equipment(self):
        for assessment in (
            SimpleNamespace(id=2, equipment_id=7, status="pending", disposition=None),
            SimpleNamespace(id=3, equipment_id=7, status="reviewed", disposition="retest_required"),
            SimpleNamespace(id=4, equipment_id=7, status="reviewed", disposition="report_withdrawal"),
        ):
            with self.subTest(assessment=assessment.id), self.assertRaises(HTTPException) as ctx:
                _validate_ic_equipment_calibration_impact(
                    equipment_id=7, assessments=[assessment]
                )
            self.assertEqual(ctx.exception.status_code, 409)

    def test_no_impact_and_other_equipment_assessments_do_not_block(self):
        _validate_ic_equipment_calibration_impact(
            equipment_id=7,
            assessments=[
                SimpleNamespace(id=2, equipment_id=7, status="reviewed", disposition="no_impact"),
                SimpleNamespace(id=3, equipment_id=8, status="pending", disposition=None),
            ],
        )

    def test_shared_equipment_gate_covers_electrical_package_and_reliability_creation(self):
        content = _source()
        for function_name in (
            "add_electrical_measurement",
            "add_package_inspection",
            "create_reliability_study",
        ):
            route = _route(content, function_name)
            self.assertIn("_check_equipment(db, payload.equipment_id)", route, function_name)

    def test_reliability_report_creation_review_and_approval_share_calibration_gate(self):
        content = _source()
        helper_start = content.index("async def _lock_ic_report_calibration_impact_context(")
        helper_end = content.index("\n\nasync def _check_equipment(", helper_start)
        helper = content[helper_start:helper_end]
        self.assertIn("EquipmentCalibrationImpactAssessment.equipment_id == equipment_id", helper)
        self.assertIn("_validate_ic_equipment_calibration_impact(", helper)
        for function_name in (
            "create_reliability_report",
            "technical_review_reliability_report",
            "approve_reliability_report",
        ):
            route = _route(content, function_name)
            self.assertIn("_lock_ic_report_calibration_impact_context(db,", route, function_name)
        for function_name in ("technical_review_reliability_report", "approve_reliability_report"):
            route = _route(content, function_name)
            self.assertLess(
                route.index("_lock_ic_report_calibration_impact_context(db,"),
                route.index("_locked_quality_report_query(ICReliabilityReport, report_id)"),
            )

    def test_reliability_pdf_export_rechecks_calibration_impact_before_report_lock(self):
        content = _source()
        route = _route(content, "download_reliability_report_pdf")
        quality_gate = route.index("_lock_ic_report_calibration_impact_context(db, study.equipment_id)")
        report_lock = route.index("_locked_quality_report_query(ICReliabilityReport, report_id)")
        self.assertLess(quality_gate, report_lock)
        self.assertIn("item.study_id != study.id", route)

    def test_equipment_is_locked_before_calibration_assessment_rows(self):
        content = _source()
        start = content.index("async def _check_equipment(")
        end = content.index("\n\n@router.", start)
        helper = content[start:end]
        equipment_lock = helper.index("select(Equipment).where(Equipment.id == equipment_id).with_for_update()")
        assessment_query = helper.index("select(EquipmentCalibrationImpactAssessment)")
        assessment_lock = helper.index(".with_for_update()", assessment_query)
        validation = helper.index("_validate_ic_equipment_calibration_impact(")
        self.assertLess(equipment_lock, assessment_query)
        self.assertLess(assessment_query, assessment_lock)
        self.assertLess(assessment_lock, validation)


if __name__ == "__main__":
    unittest.main()
