import unittest
from datetime import datetime, timezone

from sqlalchemy.dialects import sqlite

from app.api.equipment import _calibration_impact_query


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

    def test_impact_query_without_prior_pass_covers_all_history_until_calibration(self):
        end = datetime(2026, 3, 1, tzinfo=timezone.utc)
        query = _calibration_impact_query(equipment_id=7, start_at=None, end_at=end)
        sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("equipment_id = 7", sql)
        self.assertIn("measured_at <=", sql)
        self.assertNotIn("measured_at >=", sql)


if __name__ == "__main__":
    unittest.main()
