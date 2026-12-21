import unittest
from pydantic import ValidationError

from app.schemas_core import SampleEventCreate


class SampleEventSchemaTests(unittest.TestCase):
    def test_manual_note_and_observation_are_allowed(self):
        self.assertEqual(SampleEventCreate(event_type="note", notes="Checked seal").event_type, "note")
        self.assertEqual(SampleEventCreate(event_type="observation", notes="No visible damage").event_type, "observation")

    def test_lifecycle_transition_events_cannot_be_manually_forged(self):
        for event_type in (
            "received",
            "receipt_inspection",
            "custody_transfer_accepted",
            "custody_transfer_rejected",
            "disposition_completed",
            "retention_plan_approved",
        ):
            with self.subTest(event_type=event_type):
                with self.assertRaises(ValidationError):
                    SampleEventCreate(event_type=event_type, notes="manual attempt")

    def test_manual_event_text_is_trimmed_and_bounded(self):
        payload = SampleEventCreate(event_type=" note ", location=" Cabinet A ", notes=" Checked ")
        self.assertEqual(payload.event_type, "note")
        self.assertEqual(payload.location, "Cabinet A")
        self.assertEqual(payload.notes, "Checked")
        with self.assertRaises(ValidationError):
            SampleEventCreate(event_type="note", notes="x" * 2001)


if __name__ == "__main__":
    unittest.main()
