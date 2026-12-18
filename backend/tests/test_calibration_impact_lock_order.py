"""Regression coverage for equipment/calibration impact parent-first locking."""

from pathlib import Path


def _source() -> str:
    path = Path(__file__).resolve().parents[1] / "app" / "api" / "equipment.py"
    return path.read_text(encoding="utf-8")


def _route(content: str, function_name: str) -> str:
    start = content.index(f"async def {function_name}(")
    end = content.index("\n\n@router.", start)
    return content[start:end]


def test_calibration_record_locks_equipment_before_calibration_history():
    route = _route(_source(), "add_calibration")
    equipment_lock = route.index("db.get(Equipment, equipment_id, with_for_update=True)")
    calibration_history_lock = route.index(".where(EquipmentCalibration.equipment_id == equipment.id)")
    assert equipment_lock < calibration_history_lock


def test_calibration_impact_creation_locks_equipment_calibration_before_evidence():
    route = _route(_source(), "create_calibration_impact_assessment")
    equipment_lock = route.index("db.get(Equipment, equipment_id, with_for_update=True)")
    calibration_lock = route.index("db.get(EquipmentCalibration, calibration_id, with_for_update=True)")
    assessment_check = route.index("EquipmentCalibrationImpactAssessment.calibration_id == calibration_id")
    test_evidence = route.index("_locked_calibration_impact_query(")
    usage_evidence = route.index("_locked_calibration_impact_usage_query(")
    reliability_evidence = route.index("_locked_calibration_impact_reliability_study_query(")
    report_evidence = route.index("_locked_calibration_impact_reliability_reports_query(")
    assert (
        equipment_lock < calibration_lock < assessment_check < test_evidence
        < usage_evidence < reliability_evidence < report_evidence
    )


def test_calibration_impact_review_locks_parent_rows_before_assessment_and_snapshot():
    route = _route(_source(), "review_calibration_impact_assessment")
    equipment_lock = route.index("db.get(Equipment, candidate.equipment_id, with_for_update=True)")
    calibration_lock = route.index("db.get(EquipmentCalibration, candidate.calibration_id, with_for_update=True)")
    assessment_lock = route.index("_locked_calibration_impact_assessment_query(assessment_id)")
    snapshot_validation = route.index("_validate_calibration_impact_snapshot(")
    assert equipment_lock < calibration_lock < assessment_lock < snapshot_validation


def test_equipment_release_locks_equipment_before_pending_assessments():
    route = _route(_source(), "return_equipment_to_service")
    equipment_lock = route.index("db.get(Equipment, equipment_id, with_for_update=True)")
    pending_assessments = route.index("EquipmentCalibrationImpactAssessment.status == \"pending\"")
    validation = route.index("_validate_no_pending_calibration_impact_assessments(")
    assert equipment_lock < pending_assessments < validation


def test_calibration_certificate_upload_uses_equipment_then_calibration_order():
    route = _route(_source(), "upload_calibration_certificate")
    equipment_lock = route.index("_locked_equipment_query(equipment_id)")
    calibration_lock = route.index("EquipmentCalibration.id == calibration_id")
    assert equipment_lock < calibration_lock
