from datetime import datetime, timezone
import unittest
import pytest
from pydantic import ValidationError
from fastapi import HTTPException

from app.api.core import (
    _validate_no_pending_custody_transfer,
    _validate_no_whole_sample_lifecycle_reservation,
    _validate_aliquot_quantity_capacity,
    _validate_no_open_test_tasks,
)
from app.schemas_core import SampleAliquotCreate


class SampleAliquotPreparationSchemaTests(unittest.TestCase):
    def test_pending_custody_transfer_blocks_aliquot_preparation_or_approval(self):
        _validate_no_pending_custody_transfer(False)
        with self.assertRaises(HTTPException) as context:
            _validate_no_pending_custody_transfer(True)
        self.assertEqual(context.exception.status_code, 409)

    def test_whole_sample_retention_blocks_new_aliquot_preparation(self):
        with self.assertRaises(HTTPException) as context:
            _validate_no_whole_sample_lifecycle_reservation(has_retention=True, has_disposition=False)
        self.assertEqual(context.exception.status_code, 409)

    def test_open_whole_sample_disposition_blocks_new_aliquot_preparation(self):
        with self.assertRaises(HTTPException) as context:
            _validate_no_whole_sample_lifecycle_reservation(has_retention=False, has_disposition=True)
        self.assertEqual(context.exception.status_code, 409)

    def test_boolean_aliquot_quantity_and_method_id_are_rejected(self):
        base = dict(
            aliquot_code="ALQ-BOOL-001", quantity=2, unit="pcs",
            purpose="Reliability testing", preparation_method_document_id=1,
            preparation_method_version="A", preparation_condition="ESD protected",
            storage_location="Cabinet A",
        )
        for field in ("quantity", "preparation_method_document_id"):
            values = dict(base)
            values[field] = True
            with self.subTest(field=field), self.assertRaises(ValidationError):
                SampleAliquotCreate(**values)

    def test_aliquot_preparation_allowed_without_whole_sample_reservation(self):
        _validate_no_whole_sample_lifecycle_reservation(has_retention=False, has_disposition=False)

    def test_aliquot_quantity_capacity_accepts_exact_remaining_inventory(self):
        _validate_aliquot_quantity_capacity(sample_quantity=10, allocated_quantity=7, requested_quantity=3)

    def test_aliquot_quantity_capacity_blocks_over_allocation(self):
        with self.assertRaises(HTTPException) as context:
            _validate_aliquot_quantity_capacity(sample_quantity=10, allocated_quantity=7, requested_quantity=4)
        self.assertEqual(context.exception.status_code, 409)
        self.assertIn("3 pcs remaining", str(context.exception.detail))

    def test_aliquot_requires_positive_piece_quantity(self):
        with self.assertRaises(ValidationError):
            SampleAliquotCreate(
                aliquot_code="S-001-A", quantity=0, purpose="CTR test",
                preparation_method_document_id=1, preparation_method_version="A",
                preparation_condition="ESD protected", storage_location="Cabinet A",
            )

    def test_aliquot_requires_controlled_method_version_and_location(self):
        with self.assertRaises(ValidationError):
            SampleAliquotCreate(
                aliquot_code="S-001-A", quantity=2, purpose="CTR test",
                preparation_method_document_id=1, preparation_method_version=" ",
                preparation_condition="ESD protected", storage_location="Cabinet A",
            )

    def test_only_piece_count_is_supported_for_discrete_ic_samples(self):
        with self.assertRaises(ValidationError):
            SampleAliquotCreate(
                aliquot_code="S-001-A", quantity=2, unit="kg", purpose="CTR test",
                preparation_method_document_id=1, preparation_method_version="A",
                preparation_condition="ESD protected", storage_location="Cabinet A",
            )

    def test_valid_aliquot_fields_are_trimmed(self):
        payload = SampleAliquotCreate(
            aliquot_code=" S-001-A ", quantity=2, purpose=" CTR test ",
            preparation_method_document_id=1, preparation_method_version=" A ",
            preparation_condition=" ESD protected ", storage_location=" Cabinet A ",
        )
        self.assertEqual(payload.aliquot_code, "S-001-A")
        self.assertEqual(payload.purpose, "CTR test")
        self.assertEqual(payload.preparation_method_version, "A")


if __name__ == "__main__":
    unittest.main()


def test_open_ordinary_test_tasks_block_aliquot_preparation_and_approval():
    assert _validate_no_open_test_tasks(0) is None
    with pytest.raises(HTTPException) as exc:
        _validate_no_open_test_tasks(1)
    assert exc.value.status_code == 409



def test_sample_aliquot_model_guard_requires_independent_approval_provenance():
    from app.models.core import SampleAliquot, _guard_sample_aliquot_update
    from sqlalchemy.orm.attributes import set_committed_value

    def draft():
        item = SampleAliquot(prepared_by=10)
        set_committed_value(item, "status", "draft")
        set_committed_value(item, "prepared_by", 10)
        set_committed_value(item, "approved_by", None)
        set_committed_value(item, "approved_at", None)
        return item

    valid = draft()
    valid.status = "available"
    valid.approved_by = 11
    valid.approved_at = datetime.now(timezone.utc)
    _guard_sample_aliquot_update(None, None, valid)

    invalid = (
        {"approved_by": 10, "approved_at": datetime.now(timezone.utc)},
        {"approved_by": 11, "approved_at": None},
        {"approved_by": 11, "approved_at": datetime(2026, 12, 21, 12, 0)},
        {"approved_by": 11, "approved_at": datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)},
    )
    for changes in invalid:
        item = draft()
        item.status = "available"
        item.approved_by = changes["approved_by"]
        item.approved_at = changes["approved_at"]
        with pytest.raises(ValueError, match="independent positive approver"):
            _guard_sample_aliquot_update(None, None, item)
