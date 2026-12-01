import unittest
from datetime import datetime, timedelta, timezone
from pydantic import ValidationError

from app.schemas_core import SampleRetentionPlanCreate


class SampleRetentionPlanSchemaTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
