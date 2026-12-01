import unittest
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.laboratory_capabilities import CapabilityCreate, _validate_capability_approval


class IndependentLaboratoryCapabilityTests(unittest.TestCase):
    def base_payload(self, **overrides):
        values = {
            "capability_code": "OPTO-CTR-001", "test_item_code": "CTR",
            "test_item_name": "Current transfer ratio", "product_family": "Optocoupler",
            "method_document_id": 10, "method_version": "A.1", "range_min": 0,
            "range_max": 600, "range_unit": "%", "test_site": "Main laboratory",
            "accreditation_status": "non_accredited", "valid_from": datetime.now(timezone.utc),
        }
        values.update(overrides)
        return values

    def test_text_is_trimmed_and_range_is_preserved(self):
        payload = CapabilityCreate(**self.base_payload(capability_code=" OPTO-CTR-002 ", test_item_name=" CTR "))
        self.assertEqual(payload.capability_code, "OPTO-CTR-002")
        self.assertEqual(payload.test_item_name, "CTR")
        self.assertEqual(payload.range_max, 600)

    def test_range_minimum_cannot_exceed_maximum(self):
        with self.assertRaises(ValidationError):
            CapabilityCreate(**self.base_payload(range_min=10, range_max=5))

    def test_accredited_scope_requires_certificate_and_exact_scope_reference(self):
        with self.assertRaises(ValidationError):
            CapabilityCreate(**self.base_payload(accreditation_status="accredited"))
        payload = CapabilityCreate(**self.base_payload(
            accreditation_status="accredited",
            accreditation_certificate_no="CNAS L0000",
            accreditation_scope_reference="Annex page 2, item 4",
        ))
        self.assertEqual(payload.accreditation_status, "accredited")

    def test_creator_cannot_approve_and_expired_scope_cannot_be_approved(self):
        now = datetime.now(timezone.utc)
        with self.assertRaises(HTTPException) as ctx:
            _validate_capability_approval(status="draft", created_by=5, actor_id=5, valid_until=None, now=now)
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(HTTPException) as ctx:
            _validate_capability_approval(status="draft", created_by=5, actor_id=6, valid_until=now-timedelta(seconds=1), now=now)
        self.assertEqual(ctx.exception.status_code, 409)
        _validate_capability_approval(status="draft", created_by=5, actor_id=6, valid_until=None, now=now)


if __name__ == "__main__":
    unittest.main()
