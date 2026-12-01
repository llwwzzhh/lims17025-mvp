import unittest
from types import SimpleNamespace
from datetime import datetime, timezone

from sqlalchemy.dialects import sqlite

from fastapi import HTTPException

from app.api.equipment import (
    _calibration_impact_query,
    _reports_referencing_test_records,
    _validate_impact_assessment_review,
)


class EquipmentCalibrationImpactQueryTests(unittest.TestCase):
    def test_impact_query_scopes_equipment_and_calibration_window(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        end = datetime(2026, 3, 1, tzinfo=timezone.utc)
        query = _calibration_impact_query(equipment_id=7, start_at=start, end_at=end)
        sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("equipment_id = 7", sql)
        self.assertIn("measured_at >=", sql)
        self.assertIn("measured_at <=", sql)
        self.assertIn("JOIN samples", sql)
        self.assertIn("ORDER BY", sql)

    def test_issued_report_trace_matches_original_record_ids_only(self):
        reports = [
            SimpleNamespace(
                id=11, report_code="OPTO-001", version=1, status="approved", sample_id=3,
                content={"observations": [{"record_id": 101}, {"record_id": 102}]},
            ),
            SimpleNamespace(
                id=12, report_code="OPTO-002", version=1, status="approved", sample_id=4,
                content={"observations": [{"record_id": 999}]},
            ),
            SimpleNamespace(
                id=13, report_code="OPTO-003", version=1, status="draft", sample_id=3,
                content={"observations": [{"record_id": 101}]},
            ),
        ]
        matches = _reports_referencing_test_records(reports[:2], {101})
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["report_id"], 11)
        self.assertEqual(matches[0]["linked_test_record_ids"], [101])
        self.assertTrue(matches[0]["review_required"])

    def test_impact_assessment_requires_independent_review(self):
        with self.assertRaises(HTTPException) as same_actor:
            _validate_impact_assessment_review(status="pending", created_by=4, actor_id=4)
        self.assertEqual(same_actor.exception.status_code, 403)
        with self.assertRaises(HTTPException) as already_reviewed:
            _validate_impact_assessment_review(status="reviewed", created_by=4, actor_id=5)
        self.assertEqual(already_reviewed.exception.status_code, 409)
        _validate_impact_assessment_review(status="pending", created_by=4, actor_id=5)

    def test_impact_query_without_prior_pass_covers_all_history_until_calibration(self):
        end = datetime(2026, 3, 1, tzinfo=timezone.utc)
        query = _calibration_impact_query(equipment_id=7, start_at=None, end_at=end)
        sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("equipment_id = 7", sql)
        self.assertIn("measured_at <=", sql)
        self.assertNotIn("measured_at >=", sql)


if __name__ == "__main__":
    unittest.main()
