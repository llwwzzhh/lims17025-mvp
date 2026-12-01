import unittest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.core import _validate_sample_receipt_decision
from app.schemas_core import SampleReceiptInspectionCreate


class IndependentLaboratorySampleReceiptTests(unittest.TestCase):
    def test_unconditional_acceptance_requires_complete_match(self):
        payload = SampleReceiptInspectionCreate(
            quantity_received=10, packaging_condition="intact",
            seal_condition="intact", identification_match=True,
            decision="accepted",
        )
        _validate_sample_receipt_decision(
            decision=payload.decision, quantity_received=payload.quantity_received,
            declared_quantity=10, packaging_condition=payload.packaging_condition,
            seal_condition=payload.seal_condition, identification_match=payload.identification_match,
            discrepancy_notes=payload.discrepancy_notes,
        )

    def test_quantity_mismatch_cannot_be_unconditionally_accepted(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_sample_receipt_decision(
                decision="accepted", quantity_received=9, declared_quantity=10,
                packaging_condition="intact", seal_condition="intact",
                identification_match=True, discrepancy_notes=None,
            )
        self.assertEqual(ctx.exception.status_code, 422)

    def test_conditional_receipt_requires_discrepancy_record(self):
        with self.assertRaises(ValidationError):
            SampleReceiptInspectionCreate(
                quantity_received=8, packaging_condition="damaged",
                identification_match=True, decision="conditional",
            )
        payload = SampleReceiptInspectionCreate(
            quantity_received=8, packaging_condition="damaged",
            identification_match=True, decision="conditional",
            discrepancy_notes="Outer carton damaged; customer notified",
        )
        self.assertEqual(payload.decision, "conditional")

    def test_broken_seal_cannot_be_unconditionally_accepted(self):
        with self.assertRaises(ValidationError):
            SampleReceiptInspectionCreate(
                quantity_received=10, packaging_condition="intact",
                seal_condition="broken", identification_match=True,
                decision="accepted",
            )

    def test_unmatched_identification_cannot_be_accepted(self):
        with self.assertRaises(ValidationError):
            SampleReceiptInspectionCreate(
                quantity_received=10, packaging_condition="intact",
                identification_match=False, decision="accepted",
            )


if __name__ == "__main__":
    unittest.main()
