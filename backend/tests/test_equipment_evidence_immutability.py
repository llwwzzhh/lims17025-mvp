import unittest
from app.models.core import (
    EquipmentCalibration,
    EquipmentCheck,
    EquipmentMaintenance,
    EquipmentUsageRecord,
    SampleEvent,
    SampleAliquot,
    SampleRetentionPlan,
    SampleDisposition,
    _block_sample_workflow_delete,
    _block_equipment_evidence_delete,
    _block_equipment_evidence_update,
    _guard_equipment_usage_update,
    _block_equipment_usage_delete,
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


    def test_equipment_usage_closure_requires_both_end_time_and_terminal_status(self):
        from datetime import datetime, timezone
        from sqlalchemy.orm.attributes import set_committed_value

        started = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
        record = EquipmentUsageRecord(
            id=3, equipment_id=2, task_id=5, operator_user_id=4,
            started_at=started, ended_at=None, end_status=None,
            purpose="Reliability test",
        )
        for column in record.__table__.columns:
            set_committed_value(record, column.key, getattr(record, column.key))
        record.ended_at = started
        with self.assertRaisesRegex(ValueError, "both end time and terminal status"):
            _guard_equipment_usage_update(None, None, record)


if __name__ == "__main__":
    unittest.main()


    def test_equipment_usage_identity_is_immutable_and_closure_is_one_time(self):
        from datetime import datetime, timedelta, timezone
        from sqlalchemy.orm.attributes import set_committed_value

        started = datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc)
        record = EquipmentUsageRecord(
            id=1, equipment_id=2, task_id=3, operator_user_id=4,
            started_at=started, ended_at=None, end_status=None,
            purpose="Laboratory test task T-003",
        )
        for column in record.__table__.columns:
            set_committed_value(record, column.key, getattr(record, column.key))
        record.ended_at = started + timedelta(hours=2)
        record.end_status = "completed"
        _guard_equipment_usage_update(None, None, record)

        locked = EquipmentUsageRecord(
            id=2, equipment_id=2, task_id=4, operator_user_id=4,
            started_at=started, ended_at=started + timedelta(hours=1),
            end_status="completed", purpose="Laboratory test task T-004",
        )
        for column in locked.__table__.columns:
            set_committed_value(locked, column.key, getattr(locked, column.key))
        locked.purpose = "Changed usage purpose"
        with self.assertRaisesRegex(ValueError, "identity and start evidence are immutable"):
            _guard_equipment_usage_update(None, None, locked)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_equipment_usage_delete(None, None, locked)
