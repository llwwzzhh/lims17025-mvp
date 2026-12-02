import unittest

from app.models.core import SampleEvent, _block_sample_event_delete, _block_sample_event_update
from app.models.identity import AuditLog
from app.models.quality import DataCorrection, NonconformityEvent, NonconformityEvidence, RawDataRecord, _block_append_only_delete, _block_append_only_update
from app.models.identity import _block_audit_log_delete, _block_audit_log_mutation


class AppendOnlyModelGuardTests(unittest.TestCase):
    def test_raw_data_and_correction_updates_are_rejected(self):
        for item in (RawDataRecord(), DataCorrection()):
            with self.assertRaisesRegex(ValueError, "append-only"):
                _block_append_only_update(None, None, item)

    def test_nonconformity_event_updates_and_deletes_are_rejected(self):
        item = NonconformityEvent()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_append_only_update(None, None, item)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_append_only_delete(None, None, item)

    def test_evidence_metadata_update_is_rejected(self):
        item = NonconformityEvidence()
        item.description = "changed"
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_append_only_update(None, None, item)

    def test_evidence_event_link_can_be_set_once(self):
        item = NonconformityEvidence()
        item.event_id = None
        item.event_id = 12
        _block_append_only_update(None, None, item)

    def test_audit_log_update_and_delete_are_rejected(self):
        item = AuditLog()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_audit_log_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_audit_log_delete(None, None, item)


    def test_sample_timeline_events_cannot_be_updated_or_deleted(self):
        item = SampleEvent()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_sample_event_update(None, None, item)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_sample_event_delete(None, None, item)


if __name__ == "__main__":
    unittest.main()
