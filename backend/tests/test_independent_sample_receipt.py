import unittest
from types import SimpleNamespace
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.core import _validate_sample_receipt_decision, _validate_sample_contract_customer, add_sample_event
from app.schemas_core import SampleReceiptInspectionCreate, SampleEventCreate


class IndependentLaboratorySampleReceiptSchemaTests(unittest.TestCase):
    def test_boolean_received_quantity_is_rejected(self):
        with self.assertRaises(ValidationError):
            SampleReceiptInspectionCreate(
                quantity_received=True, packaging_condition="intact",
                identification_match=True, decision="accepted",
            )


class IndependentLaboratorySampleReceiptTests(unittest.IsolatedAsyncioTestCase):

    async def test_timeline_event_does_not_change_sample_lifecycle_status(self):
        class FakeSession:
            def __init__(self, sample):
                self.sample = sample
                self.added = []
            async def get(self, model, item_id):
                return self.sample if item_id == self.sample.id else None
            def add(self, item):
                self.added.append(item)
            async def commit(self):
                return None
            async def refresh(self, item):
                return None

        sample = SimpleNamespace(id=7, status="accepted_for_testing")
        db = FakeSession(sample)
        event = await add_sample_event(
            7,
            SampleEventCreate(event_type="condition_check", location="ESD cabinet", notes="Seal intact"),
            SimpleNamespace(id=11),
            db,
        )
        self.assertEqual(sample.status, "accepted_for_testing")
        self.assertEqual(event.sample_id, 7)
        self.assertTrue(any(type(item).__name__ == "AuditLog" for item in db.added))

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



def test_sample_receipt_inspection_is_append_only():
    from app.models.core import SampleReceiptInspection, _block_sample_receipt_inspection_mutation, _block_sample_workflow_delete

    item = SampleReceiptInspection(
        id=1, sample_id=7, quantity_received=10, packaging_condition="intact",
        identification_match=True, decision="accepted", reviewed_by=11,
    )
    with unittest.TestCase().assertRaisesRegex(ValueError, "append-only"):
        _block_sample_receipt_inspection_mutation(None, None, item)
    with unittest.TestCase().assertRaisesRegex(ValueError, "cannot be deleted"):
        _block_sample_workflow_delete(None, None, item)


class CrossCustomerSampleContractIsolationTests(unittest.TestCase):
    def test_sample_contract_must_belong_to_selected_customer(self):
        _validate_sample_contract_customer(
            contract_exists=True, contract_customer_id=101, selected_customer_id=101,
        )

    def test_contract_from_another_customer_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            _validate_sample_contract_customer(
                contract_exists=True, contract_customer_id=202, selected_customer_id=101,
            )
        self.assertEqual(caught.exception.status_code, 422)

    def test_missing_contract_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            _validate_sample_contract_customer(
                contract_exists=False, contract_customer_id=None, selected_customer_id=101,
            )
        self.assertEqual(caught.exception.status_code, 422)



class CrossCustomerSampleContractApiIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_sample_rejects_cross_customer_contract_before_persisting(self):
        from app.api.core import create_sample
        from app.schemas_core import SampleCreate

        class FakeSession:
            def __init__(self):
                self.added = []
                self.committed = False

            async def scalar(self, statement):
                return SimpleNamespace(id=55, customer_id=202, review_status="accepted")

            def add(self, item):
                self.added.append(item)

            async def commit(self):
                self.committed = True

        db = FakeSession()
        payload = SampleCreate(
            sample_code="CROSS-CUSTOMER-001",
            customer_id=101,
            contract_id=55,
            model="Optocoupler",
            quantity=5,
        )
        with self.assertRaises(HTTPException) as caught:
            await create_sample(payload, SimpleNamespace(id=7), db)

        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(db.added, [])
        self.assertFalse(db.committed)
