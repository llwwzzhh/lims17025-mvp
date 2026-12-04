import unittest
from app.models.core import (
    EquipmentCalibration,
    EquipmentCheck,
    EquipmentMaintenance,
    SampleEvent,
    SampleAliquot,
    SampleRetentionPlan,
    SampleDisposition,
    _block_sample_workflow_delete,
    _block_equipment_evidence_delete,
    _block_equipment_evidence_update,
    _block_sample_event_delete,
    _block_sample_event_update,
)


class EquipmentEvidenceImmutabilityTests(unittest.TestCase):
    def test_calibration_check_and_maintenance_records_are_append_only(self):
        for model in (EquipmentCalibration, EquipmentCheck, EquipmentMaintenance):
            with self.subTest(model=model.__name__):
                record = model()
                with self.assertRaisesRegex(ValueError, "append-only equipment evidence"):
                    _block_equipment_evidence_update(None, None, record)
                with self.assertRaisesRegex(ValueError, "cannot be deleted"):
                    _block_equipment_evidence_delete(None, None, record)

    def test_sample_timeline_events_are_append_only(self):
        event = SampleEvent()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_sample_event_update(None, None, event)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_sample_event_delete(None, None, event)


    def test_sample_aliquot_retention_and_disposition_history_cannot_be_deleted(self):
        for model in (SampleAliquot, SampleRetentionPlan, SampleDisposition):
            with self.subTest(model=model.__name__):
                with self.assertRaisesRegex(ValueError, "controlled history and cannot be deleted"):
                    _block_sample_workflow_delete(None, None, model())


if __name__ == "__main__":
    unittest.main()
