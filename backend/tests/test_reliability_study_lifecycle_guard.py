"""Regression tests for IC reliability study plan and lifecycle protection."""

import unittest
from datetime import datetime, timezone

from sqlalchemy.orm.attributes import set_committed_value

from app.models.semiconductor_quality import (
    ICReliabilityStudy,
    _block_reliability_study_delete,
    _guard_reliability_study_update,
)


class ICReliabilityStudyGuardTests(unittest.TestCase):
    def make_study(self, status="planned"):
        item = ICReliabilityStudy(
            id=41, study_number="REL-041", product_id=3, lot_id=4,
            test_standard="AEC-Q100", test_type="HTOL", sample_quantity=12,
            stress_conditions={"temperature_c": 125, "voltage_v": 5},
            planned_duration_hours=1000, planned_observation_hours=[0, 168, 500, 1000],
            status=status, started_at=datetime(2026, 12, 1, tzinfo=timezone.utc) if status in {"in_progress", "completed"} else None,
            completed_at=datetime(2026, 12, 8, tzinfo=timezone.utc) if status == "completed" else None,
            equipment_id=5, method_document_id=6, method_version="B",
            created_by=7, created_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        return item

    def test_reliability_study_plan_is_immutable(self):
        for field, value in (
            ("study_number", "REL-OTHER"), ("sample_quantity", 20),
            ("stress_conditions", {"temperature_c": 150}),
            ("planned_duration_hours", 2000), ("planned_observation_hours", [0, 2000]),
            ("equipment_id", 99), ("method_version", "C"), ("created_by", 99),
        ):
            with self.subTest(field=field):
                item = self.make_study()
                setattr(item, field, value)
                with self.assertRaisesRegex(ValueError, "approved plan and identity are immutable"):
                    _guard_reliability_study_update(None, None, item)

    def test_planned_study_can_start_once(self):
        item = self.make_study()
        item.status = "in_progress"
        item.started_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        _guard_reliability_study_update(None, None, item)

    def test_in_progress_study_can_complete_once(self):
        item = self.make_study(status="in_progress")
        item.status = "completed"
        item.completed_at = datetime(2026, 12, 8, tzinfo=timezone.utc)
        _guard_reliability_study_update(None, None, item)

    def test_completed_study_cannot_be_reopened_or_rewritten(self):
        item = self.make_study(status="completed")
        item.status = "in_progress"
        with self.assertRaisesRegex(ValueError, "permits only planned"):
            _guard_reliability_study_update(None, None, item)

    def test_reliability_study_history_cannot_be_deleted(self):
        with self.assertRaisesRegex(ValueError, "history cannot be deleted"):
            _block_reliability_study_delete(None, None, self.make_study())


if __name__ == "__main__":
    unittest.main()
