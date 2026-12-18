"""Regression coverage for reliability report/calibration quality-gate lock ordering."""

from pathlib import Path


def _source() -> str:
    path = Path(__file__).resolve().parents[1] / "app" / "api" / "laboratory_reliability.py"
    return path.read_text(encoding="utf-8")


def test_reliability_report_quality_context_locks_equipment_before_assessments():
    content = _source()
    start = content.index("async def _lock_reliability_report_quality_context(")
    end = content.index("\n\nasync def ", start)
    helper = content[start:end]
    equipment_lock = helper.index("select(Equipment).where(Equipment.id == study.equipment_id).with_for_update()")
    assessment_query = helper.index("select(EquipmentCalibrationImpactAssessment)")
    assessment_lock = helper.index(".with_for_update()", assessment_query)
    scope_check = helper.index("_validate_reliability_calibration_impact_scope(")
    assert equipment_lock < assessment_query < assessment_lock < scope_check


def test_reliability_report_decisions_lock_quality_context_before_report_rows():
    content = _source()
    routes = (
        ("submit_reliability_report_review", "_locked_reliability_report_query(report_id)"),
        ("technically_review_reliability_report", "_locked_reliability_report_query(report_id)"),
        ("approve_reliability_report", "_locked_reliability_report_series_query(candidate.report_code)"),
        ("create_reliability_report_revision", "_locked_reliability_report_series_query(candidate.report_code)"),
    )
    for function_name, report_lock in routes:
        start = content.index(f"async def {function_name}(")
        end = content.find("\n\n@router.", start)\n        if end < 0:\n            end = len(content)
        route = content[start:end]
        quality_context = route.index("_lock_reliability_report_quality_context(db, report_id)")
        report_lock_position = route.index(report_lock)
        assert quality_context < report_lock_position, function_name
        assert "_ensure_reliability_calibration_impact_clear" not in route


def test_reliability_report_export_delivery_and_download_lock_quality_context_first():
    content = _source()
    routes = (
        ("export_reliability_report_pdf", "LaboratoryReliabilityReport.id == report_id"),
        ("record_reliability_report_delivery", "LaboratoryReliabilityReport.id == report_id"),
        ("download_issued_reliability_report_pdf", "LaboratoryReliabilityReport.id == report_id"),
    )
    for function_name, report_lookup in routes:
        start = content.index(f"async def {function_name}(")
        end = content.find("\n\n@router.", start)\n    if end < 0:\n        end = len(content)
        route = content[start:end]
        quality_context = route.index("_lock_reliability_report_quality_context(db, report_id)")
        report_lock = route.index(report_lookup)
        assert quality_context < report_lock, function_name
        assert "_ensure_reliability_calibration_impact_clear" not in route
        assert "quality_study.id" in route


def test_reliability_replacement_delivery_locks_calibration_context_before_report_rows():
    content = _source()
    start = content.index("async def deliver_replacement_reliability_report(")
    end = content.index("\n\n@router.", start)
    route = content[start:end]
    quality_context = route.index("_lock_reliability_report_quality_context(")
    notice_lock = route.index("LaboratoryReliabilityReportNotice.id == notice_id")
    report_lock = route.index("_locked_reliability_notice_reports_query(")
    assert quality_context < notice_lock < report_lock
    assert "report.study_id != quality_study.id" in route
