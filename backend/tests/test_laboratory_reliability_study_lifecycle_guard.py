"""Regression tests for independent-laboratory reliability study lifecycle protection."""

import unittest
from types import SimpleNamespace
from datetime import datetime, timezone

from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.dialects import postgresql

from app.api.laboratory_reliability import _lock_reliability_study_with_sample, _locked_reliability_study_for_sample_query

from app.models.laboratory_reliability import (
    LaboratoryReliabilityStudy,
    _block_laboratory_reliability_study_delete,
    _guard_laboratory_reliability_study_update,
)


class ReliabilityStudyLockOrderTests(unittest.IsolatedAsyncioTestCase):
    async def test_sample_row_is_locked_before_study_row(self):
        class FakeSession:
            def __init__(self):
                self.statements = []

            async def get(self, model, identity):
                self.statements.append(("get", model.__name__, identity))
                return SimpleNamespace(sample_id=3)

            async def scalar(self, statement):
                sql = str(statement.compile(
                    dialect=postgresql.dialect(),
                    compile_kwargs={"literal_binds": True},
                )).upper()
                self.statements.append(("scalar", sql))
                return SimpleNamespace(id=3) if len(self.statements) == 2 else "locked-study"

        session = FakeSession()
        result = await _lock_reliability_study_with_sample(session, 51)
        self.assertEqual(result, "locked-study")
        self.assertEqual(session.statements[0], ("get", "LaboratoryReliabilityStudy", 51))
        self.assertIn("FROM SAMPLES", session.statements[1][1])
        self.assertIn("FOR UPDATE", session.statements[1][1])
        self.assertIn("SAMPLE_ID = 3", session.statements[2][1])
        self.assertIn("ID = 51", session.statements[2][1])
        self.assertIn("FOR UPDATE", session.statements[2][1])


class LaboratoryReliabilityStudyGuardTests(unittest.TestCase):
    def test_study_lock_is_scoped_to_owning_sample(self):
        statement = _locked_reliability_study_for_sample_query(sample_id=3, study_id=51)
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("LABORATORY_RELIABILITY_STUDIES", sql)
        self.assertIn("SAMPLE_ID = 3", sql)
        self.assertIn("ID = 51", sql)

    def make_study(self, status="planned"):
        item = LaboratoryReliabilityStudy(
            id=51, study_number="LAB-REL-051", sample_id=3, aliquot_id=4,
            product_id=5, sample_quantity=10, test_standard="JESD22-A108",
            test_type="HTOL", stress_conditions={"temperature_c": 125},
            planned_duration_hours=1000, planned_observation_hours=[0, 168, 500, 1000],
            specification_revision="A", equipment_id=6, method_document_id=7,
            method_version="C", status=status,
            started_at=datetime(2026, 12, 1, tzinfo=timezone.utc) if status in {"in_progress", "paused", "completed"} else None,
            completed_at=datetime(2026, 12, 8, tzinfo=timezone.utc) if status == "completed" else None,
            created_by=8, created_at=datetime(2026, 11, 30, tzinfo=timezone.utc),
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        return item

    def test_approved_study_plan_and_identity_are_immutable(self):
        for field, value in (
            ("study_number", "LAB-REL-OTHER"), ("sample_id", 99),
            ("aliquot_id", 99), ("sample_quantity", 20),
            ("stress_conditions", {"temperature_c": 150}),
            ("planned_duration_hours", 2000), ("planned_observation_hours", [0, 2000]),
            ("equipment_id", 99), ("method_version", "D"), ("created_by", 99),
        ):
            with self.subTest(field=field):
                item = self.make_study()
                setattr(item, field, value)
                with self.assertRaisesRegex(ValueError, "approved plan and identity are immutable"):
                    _guard_laboratory_reliability_study_update(None, None, item)

    def test_planned_study_can_start_once(self):
        item = self.make_study()
        item.status = "in_progress"
        item.started_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        _guard_laboratory_reliability_study_update(None, None, item)

    def test_running_study_can_pause_and_resume_without_timestamp_rewrite(self):
        item = self.make_study(status="in_progress")
        item.status = "paused"
        _guard_laboratory_reliability_study_update(None, None, item)

        item = self.make_study(status="paused")
        item.status = "in_progress"
        _guard_laboratory_reliability_study_update(None, None, item)

    def test_running_study_can_complete_once(self):
        item = self.make_study(status="in_progress")
        item.status = "completed"
        item.completed_at = datetime(2026, 12, 8, tzinfo=timezone.utc)
        _guard_laboratory_reliability_study_update(None, None, item)

    def test_completed_study_cannot_be_reopened_or_deleted(self):
        item = self.make_study(status="completed")
        item.status = "in_progress"
        with self.assertRaisesRegex(ValueError, "lifecycle transition is not permitted"):
            _guard_laboratory_reliability_study_update(None, None, item)
        with self.assertRaisesRegex(ValueError, "history cannot be deleted"):
            _block_laboratory_reliability_study_delete(None, None, self.make_study(status="completed"))


if __name__ == "__main__":
    unittest.main()
