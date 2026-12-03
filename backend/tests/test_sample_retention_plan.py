import unittest
import pytest
from datetime import datetime, timedelta, timezone
from pydantic import ValidationError
from fastapi import HTTPException

from app.schemas_core import SampleRetentionPlanCreate
from app.models.core import SampleRetentionPlan
from app.api.core import (
    _validate_no_open_test_tasks,
    _validate_whole_sample_retention_eligibility,
    _validate_aliquot_retention_eligibility,
    _validate_no_pending_custody_transfer,
    _validate_no_open_disposition_for_retention,
)


class SampleRetentionPlanSchemaTests(unittest.TestCase):
    def test_pending_custody_transfer_blocks_retention_plan_changes(self):
        _validate_no_pending_custody_transfer(False)
        with self.assertRaises(HTTPException) as context:
            _validate_no_pending_custody_transfer(True)
        self.assertEqual(context.exception.status_code, 409)

    def test_open_disposition_blocks_retention_plan_creation_and_approval(self):
        _validate_no_open_disposition_for_retention(False)
        with self.assertRaises(HTTPException) as context:
            _validate_no_open_disposition_for_retention(True)
        self.assertEqual(context.exception.status_code, 409)

    def test_whole_sample_retention_rejects_unresolved_aliquots_or_reliability_studies(self):
        _validate_whole_sample_retention_eligibility(0, 0)
        with self.assertRaises(HTTPException):
            _validate_whole_sample_retention_eligibility(1, 0)
        with self.assertRaises(HTTPException):
            _validate_whole_sample_retention_eligibility(0, 1)

    def test_aliquot_retention_rejects_an_existing_whole_sample_reservation(self):
        _validate_aliquot_retention_eligibility(False)
        with self.assertRaises(HTTPException):
            _validate_aliquot_retention_eligibility(True)

    def valid(self, **overrides):
        data = {
            "retention_until": datetime.now(timezone.utc) + timedelta(days=30),
            "storage_location": " ESD Cabinet A ",
            "storage_conditions": " 23 C, 40-60% RH, ESD protected ",
            "responsible_user_id": 2,
            "change_reason": " Contractual retention period ",
        }
        data.update(overrides)
        return data

    def test_retention_deadline_requires_timezone(self):
        with self.assertRaises(ValidationError):
            SampleRetentionPlanCreate(**self.valid(retention_until=datetime.now()))

    def test_retention_location_conditions_and_reason_are_required(self):
        with self.assertRaises(ValidationError):
            SampleRetentionPlanCreate(**self.valid(storage_location="   "))

    def test_retention_fields_are_trimmed(self):
        payload = SampleRetentionPlanCreate(**self.valid())
        self.assertEqual(payload.storage_location, "ESD Cabinet A")
        self.assertEqual(payload.storage_conditions, "23 C, 40-60% RH, ESD protected")
        self.assertEqual(payload.change_reason, "Contractual retention period")




class SampleRetentionDatabaseConstraintTests(unittest.TestCase):
    def test_target_revision_pair_is_database_unique_including_whole_sample(self):
        index = next(
            item for item in SampleRetentionPlan.__table__.indexes
            if item.name == "uq_sample_retention_plan_target_revision"
        )
        self.assertTrue(index.unique)
        self.assertEqual(len(index.expressions), 3)
        self.assertIn("coalesce", str(index.expressions[1]).lower())


    def test_only_one_active_and_draft_plan_per_target(self):
        indexes = {
            item.name: item
            for item in SampleRetentionPlan.__table__.indexes
        }
        for name, status in (
            ("uq_sample_retention_plan_active_target", "active"),
            ("uq_sample_retention_plan_draft_target", "draft"),
        ):
            index = indexes[name]
            self.assertTrue(index.unique)
            self.assertEqual(
                str(index.dialect_options["sqlite"]["where"]),
                f"status = '{status}'",
            )
            self.assertEqual(
                str(index.dialect_options["postgresql"]["where"]),
                f"status = '{status}'",
            )


if __name__ == "__main__":
    unittest.main()


def test_open_ordinary_test_tasks_block_retention_changes():
    assert _validate_no_open_test_tasks(0) is None
    with pytest.raises(HTTPException) as exc:
        _validate_no_open_test_tasks(1)
    assert exc.value.status_code == 409


def test_invalid_open_test_task_count_is_rejected():
    with pytest.raises(HTTPException) as exc:
        _validate_no_open_test_tasks(-1)
    assert exc.value.status_code == 409
