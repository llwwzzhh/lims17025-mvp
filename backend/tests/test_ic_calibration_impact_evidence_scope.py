from datetime import datetime, timezone
import unittest

from sqlalchemy.dialects import postgresql

from app.api.equipment import (
    _calibration_impact_ic_electrical_query,
    _calibration_impact_ic_package_query,
    _calibration_impact_ic_reliability_study_query,
    _locked_calibration_impact_ic_electrical_query,
    _locked_calibration_impact_ic_package_query,
    _locked_calibration_impact_ic_reliability_study_query,
    _locked_calibration_impact_ic_reliability_reports_query,
    _validate_calibration_impact_snapshot,
)
from app.models.semiconductor_quality import ICElectricalMeasurement, ICPackageInspection, ICReliabilityStudy
from fastapi import HTTPException


class ICCalibrationImpactEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.end = datetime(2026, 6, 1, tzinfo=timezone.utc)

    def test_electrical_candidate_query_is_equipment_and_interval_scoped(self):
        query = _calibration_impact_ic_electrical_query(
            equipment_id=9, start_at=self.start, end_at=self.end
        )
        sql = str(query.compile(dialect=postgresql.dialect()))
        self.assertIn("ic_electrical_measurements.equipment_id", sql)
        self.assertIn("ic_electrical_measurements.measured_at", sql)
        self.assertIn("ORDER BY ic_electrical_measurements.measured_at", sql)

    def test_package_candidate_query_is_equipment_and_interval_scoped(self):
        query = _calibration_impact_ic_package_query(
            equipment_id=9, start_at=self.start, end_at=self.end
        )
        sql = str(query.compile(dialect=postgresql.dialect()))
        self.assertIn("ic_package_inspections.equipment_id", sql)
        self.assertIn("ic_package_inspections.inspected_at", sql)
        self.assertIn("ORDER BY ic_package_inspections.inspected_at", sql)

    def test_candidate_queries_lock_rows_during_assessment_and_review(self):
        for query in (
            _locked_calibration_impact_ic_electrical_query(
                equipment_id=9, start_at=self.start, end_at=self.end
            ),
            _locked_calibration_impact_ic_package_query(
                equipment_id=9, start_at=self.start, end_at=self.end
            ),
        ):
            self.assertTrue(query._for_update_arg is not None)

    def test_ic_reliability_candidate_query_is_equipment_and_interval_scoped(self):
        query = _calibration_impact_ic_reliability_study_query(
            equipment_id=9, start_at=self.start, end_at=self.end
        )
        sql = str(query.compile(dialect=postgresql.dialect()))
        self.assertIn("ic_reliability_studies.equipment_id", sql)
        self.assertIn("ic_reliability_studies.started_at", sql)
        self.assertIn("ic_reliability_studies.completed_at", sql)
        self.assertIn("ic_reliability_studies.started_at IS NULL", sql)
        self.assertIn("ORDER BY ic_reliability_studies.started_at", sql)

    def test_ic_reliability_candidate_query_locks_rows(self):
        query = _locked_calibration_impact_ic_reliability_study_query(
            equipment_id=9, start_at=self.start, end_at=self.end
        )
        self.assertIsNotNone(query._for_update_arg)

    def test_ic_reliability_report_query_is_study_scoped_and_ordered(self):
        query = _locked_calibration_impact_ic_reliability_reports_query({31, 32})
        sql = str(query.compile(dialect=postgresql.dialect()))
        self.assertIn("ic_reliability_reports.study_id", sql)
        self.assertIn("ORDER BY ic_reliability_reports.report_code", sql)
        self.assertTrue(any(isinstance(value, (list, tuple)) and set(value) == {31, 32} for value in query.compile(dialect=postgresql.dialect()).params.values()))
        self.assertIsNotNone(query._for_update_arg)

    def test_ic_reliability_report_query_is_empty_when_no_candidate_studies(self):
        query = _locked_calibration_impact_ic_reliability_reports_query(set())
        sql = str(query.compile(dialect=postgresql.dialect()))
        self.assertIn("ic_reliability_reports.id", sql)
        self.assertIn("WHERE", sql)
        self.assertIn(-1, query.compile(dialect=postgresql.dialect()).params.values())
        self.assertIsNotNone(query._for_update_arg)

    def test_snapshot_detects_ic_reliability_evidence_changes(self):
        base = dict(
            recorded_test_ids=[], current_test_ids=set(),
            recorded_usage_ids=[], current_usage_ids=set(),
            recorded_task_ids=[], current_task_ids=set(),
            recorded_report_ids=[], current_report_ids=set(),
        )
        with self.assertRaises(HTTPException):
            _validate_calibration_impact_snapshot(
                **base,
                recorded_ic_reliability_study_ids=[31],
                current_ic_reliability_study_ids={31, 32},
                recorded_ic_reliability_report_ids=[41],
                current_ic_reliability_report_ids={41},
            )
        with self.assertRaises(HTTPException):
            _validate_calibration_impact_snapshot(
                **base,
                recorded_ic_reliability_study_ids=[31],
                current_ic_reliability_study_ids={31},
                recorded_ic_reliability_report_ids=[41],
                current_ic_reliability_report_ids=set(),
            )

    def test_snapshot_detects_added_or_removed_ic_evidence(self):
        base = dict(
            recorded_test_ids=[], current_test_ids=set(),
            recorded_usage_ids=[], current_usage_ids=set(),
            recorded_task_ids=[], current_task_ids=set(),
            recorded_report_ids=[], current_report_ids=set(),
        )
        with self.assertRaises(HTTPException):
            _validate_calibration_impact_snapshot(
                **base,
                recorded_ic_electrical_ids=[10],
                current_ic_electrical_ids={10, 11},
            )
        with self.assertRaises(HTTPException):
            _validate_calibration_impact_snapshot(
                **base,
                recorded_ic_package_ids=[20],
                current_ic_package_ids=set(),
            )

    def test_matching_ic_evidence_snapshot_is_accepted(self):
        _validate_calibration_impact_snapshot(
            recorded_test_ids=[], current_test_ids=set(),
            recorded_usage_ids=[], current_usage_ids=set(),
            recorded_task_ids=[], current_task_ids=set(),
            recorded_report_ids=[], current_report_ids=set(),
            recorded_ic_electrical_ids=[10],
            current_ic_electrical_ids={10},
            recorded_ic_package_ids=[20],
            current_ic_package_ids={20},
        )

    def test_matching_ic_reliability_snapshot_is_accepted(self):
        _validate_calibration_impact_snapshot(
            recorded_test_ids=[], current_test_ids=set(),
            recorded_usage_ids=[], current_usage_ids=set(),
            recorded_task_ids=[], current_task_ids=set(),
            recorded_report_ids=[], current_report_ids=set(),
            recorded_ic_reliability_study_ids=[31],
            current_ic_reliability_study_ids={31},
            recorded_ic_reliability_report_ids=[41, 42],
            current_ic_reliability_report_ids={41, 42},
        )

    def test_snapshot_rejects_duplicate_ic_reliability_ids(self):
        base = dict(
            recorded_test_ids=[], current_test_ids=set(),
            recorded_usage_ids=[], current_usage_ids=set(),
            recorded_task_ids=[], current_task_ids=set(),
            recorded_report_ids=[], current_report_ids=set(),
        )
        with self.assertRaises(HTTPException):
            _validate_calibration_impact_snapshot(
                **base,
                recorded_ic_reliability_study_ids=[31, 31],
                current_ic_reliability_study_ids={31},
            )


if __name__ == "__main__":
    unittest.main()
