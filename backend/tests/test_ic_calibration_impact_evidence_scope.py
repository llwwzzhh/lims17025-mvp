from datetime import datetime, timezone
import unittest

from sqlalchemy.dialects import postgresql

from app.api.equipment import (
    _calibration_impact_ic_electrical_query,
    _calibration_impact_ic_package_query,
    _locked_calibration_impact_ic_electrical_query,
    _locked_calibration_impact_ic_package_query,
    _validate_calibration_impact_snapshot,
)
from app.models.semiconductor_quality import ICElectricalMeasurement, ICPackageInspection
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


if __name__ == "__main__":
    unittest.main()
