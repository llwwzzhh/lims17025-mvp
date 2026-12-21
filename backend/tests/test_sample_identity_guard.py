"""Sample identity and receipt evidence mutation guards."""
import unittest
from pydantic import ValidationError
from datetime import datetime, timezone

from sqlalchemy.orm.attributes import set_committed_value

from app.models.core import Sample, _guard_sample_identity_update


class SampleIdentityGuardTests(unittest.TestCase):
    def make_sample(self):
        sample = Sample(
            id=1, sample_code="S-2026-001", customer_id=2, contract_id=3,
            manufacturer="IC Manufacturer", model="OPTO-001",
            lot_number="LOT-001", serial_number="SN-001", quantity=20,
            condition_on_receipt="Sealed original packaging",
            receipt_status="accepted_for_testing", status="accepted_for_testing",
            current_location="Receiving", received_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            created_by=4,
        )
        for column in sample.__table__.columns:
            set_committed_value(sample, column.key, getattr(sample, column.key))
        return sample

    def test_sample_identity_and_receipt_fields_are_immutable(self):
        fields = (
            "sample_code", "customer_id", "contract_id", "manufacturer",
            "model", "lot_number", "serial_number", "quantity",
            "condition_on_receipt", "received_at", "created_by",
        )
        for field in fields:
            with self.subTest(field=field):
                sample = self.make_sample()
                value = getattr(sample, field)
                setattr(sample, field, value + 1 if isinstance(value, int) else str(value) + "-changed")
                with self.assertRaisesRegex(ValueError, "identity and receipt evidence are immutable"):
                    _guard_sample_identity_update(None, None, sample)

    def test_controlled_sample_status_and_location_can_change(self):
        sample = self.make_sample()
        sample.status = "in_testing"
        sample.current_location = "Electrical test area"
        _guard_sample_identity_update(None, None, sample)


if __name__ == "__main__":
    unittest.main()



class SampleAndContractNumericSchemaTests(unittest.TestCase):
    def test_sample_rejects_boolean_ids_and_quantity(self):
        from app.schemas_core import SampleCreate
        base = dict(
            sample_code="S-2026-BOOL", customer_id=1, contract_id=2,
            model="OPTO-001", quantity=10,
        )
        for field in ("customer_id", "contract_id", "quantity"):
            values = dict(base)
            values[field] = True
            with self.subTest(field=field), self.assertRaises(ValidationError):
                SampleCreate(**values)

    def test_contract_rejects_boolean_customer_id(self):
        from app.schemas_core import ContractCreate
        with self.assertRaises(ValidationError):
            ContractCreate(
                contract_code="C-BOOL-001", customer_id=True,
                scope="Optocoupler reliability testing",
            )
