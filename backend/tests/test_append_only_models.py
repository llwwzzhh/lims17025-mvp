import unittest

from app.models.core import DocumentVersion, SampleEvent, _block_sample_event_delete, _block_sample_event_update
from app.models.identity import AuditLog
from app.models.quality import CAPADueDateExtension, CAPAEvidenceLink, DataCorrection, NonconformityEvent, NonconformityEvidence, RawDataRecord, WorkflowReview, _block_append_only_delete, _block_append_only_update, _block_capa_extension_mutation
from app.models.identity import _block_audit_log_delete, _block_audit_log_mutation
from app.models.semiconductor_quality import ICReliabilityObservation, ICFailureAnalysisEvidence, ICFailureAnalysisAttachment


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



    def test_audit_log_actor_foreign_key_restricts_user_deletion(self):
        foreign_key = next(
            fk for fk in AuditLog.__table__.foreign_keys
            if fk.parent.name == "actor_user_id"
        )
        self.assertEqual(foreign_key.ondelete, "RESTRICT")


    def test_sample_timeline_events_cannot_be_updated_or_deleted(self):
        item = SampleEvent()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_sample_event_update(None, None, item)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_sample_event_delete(None, None, item)


    def test_reliability_and_fa_evidence_foreign_keys_restrict_parent_deletion(self):
        checks = (
            (ICReliabilityObservation, "study_id", "RESTRICT"),
            (ICFailureAnalysisEvidence, "case_id", "RESTRICT"),
            (ICFailureAnalysisAttachment, "case_id", "RESTRICT"),
        )
        for model, column_name, expected in checks:
            foreign_key = next(
                fk for fk in model.__table__.foreign_keys
                if fk.parent.name == column_name
            )
            self.assertEqual(foreign_key.ondelete, expected)


    def test_document_version_foreign_key_restricts_parent_deletion(self):
        foreign_key = next(
            fk for fk in DocumentVersion.__table__.foreign_keys
            if fk.parent.name == "document_id"
        )
        self.assertEqual(foreign_key.ondelete, "RESTRICT")


    def test_sample_event_foreign_key_restricts_parent_sample_deletion(self):
        foreign_key = next(
            fk for fk in SampleEvent.__table__.foreign_keys
            if fk.parent.name == "sample_id"
        )
        self.assertEqual(foreign_key.ondelete, "RESTRICT")


    def test_workflow_review_and_capa_evidence_link_are_immutable(self):
        for item in (WorkflowReview(), CAPAEvidenceLink()):
            with self.subTest(model=type(item).__name__):
                with self.assertRaisesRegex(ValueError, "append-only"):
                    _block_append_only_update(None, None, item)
                with self.assertRaisesRegex(ValueError, "cannot be deleted"):
                    _block_append_only_delete(None, None, item)

    def test_capa_extension_allows_only_one_pending_to_final_review(self):
        item = CAPADueDateExtension(status="pending")
        item.status = "approved"
        item.reviewed_by = 9
        item.review_notes = "Reviewed independently"
        _block_capa_extension_mutation(None, None, item)

    def test_capa_extension_request_fields_cannot_be_changed(self):
        item = CAPADueDateExtension(status="pending")
        item.reason = "altered request"
        with self.assertRaisesRegex(ValueError, "only one pending-to-final"):
            _block_capa_extension_mutation(None, None, item)

    def test_capa_extension_cannot_be_deleted(self):
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_append_only_delete(None, None, CAPADueDateExtension())


if __name__ == "__main__":
    unittest.main()



class OptocouplerHistoryProtectionTests(unittest.TestCase):
    def test_issued_report_delivery_notice_and_retest_are_append_only(self):
        from app.models.optocoupler import (
            ICOptocouplerReport,
            ICOptocouplerRetest,
            LaboratoryOptocouplerReportDelivery,
            LaboratoryOptocouplerReportNotice,
            LaboratoryOptocouplerRetest,
            _block_opto_history_delete,
            _block_opto_history_mutation,
        )
        for model in (
            ICOptocouplerRetest,
            LaboratoryOptocouplerReportDelivery,
            LaboratoryOptocouplerReportNotice,
            LaboratoryOptocouplerRetest,
        ):
            with self.subTest(model=model.__name__):
                item = model()
                with self.assertRaisesRegex(ValueError, "append-only"):
                    _block_opto_history_mutation(None, None, item)
                with self.assertRaisesRegex(ValueError, "append-only"):
                    _block_opto_history_delete(None, None, item)

        from app.models.optocoupler import _guard_ic_opto_report_update
        snapshot = ICOptocouplerReport()
        snapshot.status = "approved"
        _guard_ic_opto_report_update(None, None, snapshot)
        snapshot.content = {"tampered": True}
        with self.assertRaisesRegex(ValueError, "snapshot is immutable"):
            _guard_ic_opto_report_update(None, None, snapshot)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_opto_history_delete(None, None, ICOptocouplerReport())

    def test_report_history_foreign_keys_use_restrict(self):
        from app.models.optocoupler import (
            ICOptocouplerRetest,
            LaboratoryOptocouplerDataCorrection,
            LaboratoryOptocouplerReport,
            LaboratoryOptocouplerReportDelivery,
            LaboratoryOptocouplerReportNotice,
            LaboratoryOptocouplerRetest,
        )
        checks = (
            (LaboratoryOptocouplerReport, "supersedes_report_id"),
            (LaboratoryOptocouplerReportDelivery, "report_id"),
            (LaboratoryOptocouplerReportDelivery, "replaces_delivery_id"),
            (LaboratoryOptocouplerDataCorrection, "report_id"),
            (LaboratoryOptocouplerDataCorrection, "test_record_id"),
            (LaboratoryOptocouplerReportNotice, "original_report_id"),
            (LaboratoryOptocouplerReportNotice, "replacement_report_id"),
            (LaboratoryOptocouplerReportNotice, "original_delivery_id"),
            (LaboratoryOptocouplerReportNotice, "replacement_delivery_id"),
            (LaboratoryOptocouplerRetest, "original_test_record_id"),
            (LaboratoryOptocouplerRetest, "retest_test_record_id"),
            (ICOptocouplerRetest, "original_test_record_id"),
            (ICOptocouplerRetest, "retest_test_record_id"),
        )
        for model, column_name in checks:
            with self.subTest(model=model.__name__, column=column_name):
                foreign_key = next(
                    fk for fk in model.__table__.foreign_keys
                    if fk.parent.name == column_name
                )
                self.assertEqual(foreign_key.ondelete, "RESTRICT")


class OptocouplerImportBatchProtectionTests(unittest.TestCase):
    def test_import_batch_source_fields_are_immutable_but_commit_state_can_change(self):
        from app.models.optocoupler import (
            LaboratoryOptocouplerImportBatch,
            _guard_import_batch_update,
        )
        batch = LaboratoryOptocouplerImportBatch()
        batch.raw_file_data = b"tampered"
        with self.assertRaisesRegex(ValueError, "source evidence is immutable"):
            _guard_import_batch_update(None, None, batch)

        committed = LaboratoryOptocouplerImportBatch()
        committed.status = "committed"
        committed.committed_by = 7
        _guard_import_batch_update(None, None, committed)

    def test_import_batch_cannot_be_deleted(self):
        from app.models.optocoupler import (
            LaboratoryOptocouplerImportBatch,
            _block_import_batch_delete,
        )
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_import_batch_delete(None, None, LaboratoryOptocouplerImportBatch())

    def test_test_record_import_batch_foreign_key_restricts_deletion(self):
        from app.models.optocoupler import LaboratoryOptocouplerTestRecord
        foreign_key = next(
            fk for fk in LaboratoryOptocouplerTestRecord.__table__.foreign_keys
            if fk.parent.name == "import_batch_id"
        )
        self.assertEqual(foreign_key.ondelete, "RESTRICT")

class SemiconductorEvidenceProtectionTests(unittest.TestCase):
    def test_reliability_observations_and_fa_evidence_are_append_only(self):
        from app.models.semiconductor_quality import (
            ICReliabilityObservation,
            ICElectricalMeasurement,
            ICPackageInspection,
            ICFailureAnalysisEvent,
            ICFailureAnalysisEvidence,
            ICFailureAnalysisAttachment,
            _block_semiconductor_evidence_mutation,
            _block_semiconductor_evidence_delete,
        )
        for model in (ICReliabilityObservation, ICElectricalMeasurement, ICPackageInspection, ICFailureAnalysisEvent, ICFailureAnalysisEvidence, ICFailureAnalysisAttachment):
            with self.subTest(model=model.__name__):
                item = model()
                with self.assertRaisesRegex(ValueError, "append-only"):
                    _block_semiconductor_evidence_mutation(None, None, item)
                with self.assertRaisesRegex(ValueError, "cannot be deleted"):
                    _block_semiconductor_evidence_delete(None, None, item)

    def test_reliability_report_snapshot_allows_review_but_not_content_changes(self):
        from app.models.semiconductor_quality import (
            ICReliabilityReport,
            _guard_reliability_report_update,
            _block_semiconductor_evidence_delete,
        )
        report = ICReliabilityReport()
        report.status = "approved"
        report.approved_by = 8
        _guard_reliability_report_update(None, None, report)
        report.content = {"result": "altered"}
        with self.assertRaisesRegex(ValueError, "snapshot is immutable"):
            _guard_reliability_report_update(None, None, report)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_semiconductor_evidence_delete(None, None, report)

    def test_package_inspection_report_is_append_only(self):
        from app.models.semiconductor_quality import (
            ICPackageInspectionReport,
            _block_semiconductor_evidence_mutation,
            _block_semiconductor_evidence_delete,
        )
        item = ICPackageInspectionReport()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_semiconductor_evidence_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_semiconductor_evidence_delete(None, None, item)

    def test_nested_json_changes_are_tracked_for_immutable_reports(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from sqlalchemy import inspect
        from app.models.optocoupler import ICOptocouplerReport, LaboratoryOptocouplerReport
        from app.models.semiconductor_quality import ICReliabilityReport

        for model in (ICOptocouplerReport, LaboratoryOptocouplerReport, ICReliabilityReport):
            with self.subTest(model=model.__name__):
                item = model()
                item.content = {"results": {"value": 1}}
                set_committed_value(item, "content", item.content)
                item.content["results"]["value"] = 2
                self.assertTrue(inspect(item).attrs.content.history.has_changes())

    def test_deeply_nested_dict_and_list_mutations_are_tracked(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from sqlalchemy import inspect
        from app.models.optocoupler import LaboratoryOptocouplerImportBatch
        from app.models.semiconductor_quality import ICReliabilityObservation

        batch = LaboratoryOptocouplerImportBatch()
        batch.template_snapshot = {"columns": [{"mapping": {"value": "V"}}]}
        set_committed_value(batch, "template_snapshot", batch.template_snapshot)
        batch.template_snapshot["columns"][0]["mapping"]["value"] = "tampered"
        self.assertTrue(inspect(batch).attrs.template_snapshot.history.has_changes())

        observation = ICReliabilityObservation()
        observation.measurements = {"electrical": [{"value": 1.0}]}
        set_committed_value(observation, "measurements", observation.measurements)
        observation.measurements["electrical"][0]["value"] = 2.0
        self.assertTrue(inspect(observation).attrs.measurements.history.has_changes())

    def test_nested_original_import_mapping_mutation_is_rejected_by_guard(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.optocoupler import (
            LaboratoryOptocouplerImportBatch,
            _guard_import_batch_update,
        )
        batch = LaboratoryOptocouplerImportBatch()
        batch.template_snapshot = {"mapping": {"voltage": "V"}}
        set_committed_value(batch, "template_snapshot", batch.template_snapshot)
        batch.template_snapshot["mapping"]["voltage"] = "changed"
        with self.assertRaisesRegex(ValueError, "source evidence is immutable"):
            _guard_import_batch_update(None, None, batch)

    def test_reliability_and_package_report_source_links_restrict_deletion(self):
        from app.models.semiconductor_quality import (
            ICReliabilityReport,
            ICPackageInspectionReport,
        )
        checks = (
            (ICReliabilityReport, "study_id"),
            (ICReliabilityReport, "supersedes_report_id"),
            (ICPackageInspectionReport, "lot_id"),
            (ICPackageInspectionReport, "supersedes_report_id"),
        )
        for model, column_name in checks:
            with self.subTest(model=model.__name__, column=column_name):
                foreign_key = next(
                    fk for fk in model.__table__.foreign_keys
                    if fk.parent.name == column_name
                )
                self.assertEqual(foreign_key.ondelete, "RESTRICT")

    def test_customer_report_and_correction_source_links_restrict_deletion(self):
        from app.models.optocoupler import (
            ICOptocouplerReport,
            LaboratoryOptocouplerReport,
            LaboratoryOptocouplerDataCorrection,
        )
        checks = (
            (ICOptocouplerReport, "product_id"),
            (ICOptocouplerReport, "lot_id"),
            (LaboratoryOptocouplerReport, "sample_id"),
            (LaboratoryOptocouplerReport, "product_id"),
            (LaboratoryOptocouplerDataCorrection, "complaint_id"),
        )
        for model, column_name in checks:
            with self.subTest(model=model.__name__, column=column_name):
                foreign_key = next(
                    fk for fk in model.__table__.foreign_keys
                    if fk.parent.name == column_name
                )
                self.assertEqual(foreign_key.ondelete, "RESTRICT")
