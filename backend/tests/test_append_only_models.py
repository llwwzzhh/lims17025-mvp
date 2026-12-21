from app.models.core import _validate_sample_event_insert
from datetime import datetime, timezone
import unittest
from sqlalchemy import inspect
from sqlalchemy.orm.attributes import set_committed_value

from app.models.core import DocumentVersion, SampleEvent, EquipmentCalibration, EquipmentCheck, EquipmentMaintenance, _block_sample_event_delete, _block_sample_event_update, _block_equipment_evidence_update, _block_equipment_evidence_delete
from app.models.identity import AuditLog
from app.models.laboratory_complaints import LaboratoryComplaint, _validate_laboratory_complaint_insert
from app.models.quality import CAPADueDateExtension, CAPAEvidenceLink, DataCorrection, NonconformityEvent, NonconformityEvidence, RawDataRecord, Report, WorkflowReview, _block_append_only_delete, _block_append_only_update, _block_capa_extension_mutation, _protect_report_snapshot_update
from app.models.identity import _block_audit_log_delete, _block_audit_log_mutation
from app.models.semiconductor_quality import ICReliabilityObservation, ICFailureAnalysisEvidence, ICFailureAnalysisAttachment
from app.models.environmental_conditions import EnvironmentalConditionReading, _block_environment_reading_mutation, _block_environment_reading_delete
from app.models.management_review_actions import ManagementReviewActionEvent, _block_management_review_action_event_mutation, _block_management_review_action_event_delete
from app.models.audit_finding_links import AuditFindingNonconformityLink, _block_audit_finding_link_mutation, _block_audit_finding_link_delete
from app.models.optocoupler import (
    LaboratoryOptocouplerDataCorrection, LaboratoryOptocouplerReportDelivery,
    LaboratoryOptocouplerReportArtifact, LaboratoryOptocouplerLegacySnapshotVerification,
    LaboratoryOptocouplerLegacyDeliveryArtifact, LaboratoryOptocouplerReportNotice,
    LaboratoryOptocouplerReportNoticeFollowUpEvent, LaboratoryOptocouplerReportDisputeQualityLink,
    _guard_data_correction_update, _block_opto_history_mutation, _block_opto_history_delete,
    _validate_opto_report_notice_insert,
    _validate_opto_report_notice_follow_up_event_insert,
    _validate_opto_report_notice_follow_up_sequence_insert,
    _validate_opto_report_dispute_quality_link_insert,
)


class LaboratoryComplaintInsertGuardTests(unittest.TestCase):
    def _values(self):
        from datetime import datetime, timezone
        return {
            "complaint_code": "CMP-INSERT-001",
            "customer_id": 12,
            "sample_id": 23,
            "report_id": None,
            "laboratory_report_id": 34,
            "source": "customer",
            "subject": "Optocoupler CTR result dispute",
            "description": "Customer disputes the reported CTR test result and requests investigation.",
            "received_at": datetime(2026, 12, 9, 10, tzinfo=timezone.utc),
            "status": "received",
            "created_by": 45,
        }

    def test_complaint_insert_requires_received_state_and_clean_initial_evidence(self):
        item = LaboratoryComplaint(**self._values())
        _validate_laboratory_complaint_insert(None, None, item)
        self.assertEqual(item.status, "received")
        self.assertIsNotNone(item.created_at.tzinfo)

        invalid = (
            {"status": "closed"},
            {"customer_id": True},
            {"created_by": False},
            {"sample_id": True},
            {"report_id": 99},
            {"source": "internal"},
            {"subject": "   "},
            {"description": "   "},
            {"received_at": None},
            {"assigned_to": 88},
            {"response_reviewed_by": 89},
            {"closed_by": 90},
        )
        for changes in invalid:
            values = {**self._values(), **changes}
            if "report_id" in changes:
                values["laboratory_report_id"] = 34
            candidate = LaboratoryComplaint(**values)
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    _validate_laboratory_complaint_insert(None, None, candidate)

    def test_complaint_insert_rejects_ambiguous_report_lineage_and_naive_time(self):
        from datetime import datetime, timedelta, timezone
        for changes in (
            {"report_id": 56},
            {"received_at": datetime(2026, 12, 9, 10)},
            {"received_at": datetime.now(timezone.utc) + timedelta(days=1)},
        ):
            candidate = LaboratoryComplaint(**{**self._values(), **changes})
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    _validate_laboratory_complaint_insert(None, None, candidate)

    def test_controlled_complaint_record_cannot_be_deleted(self):
        from app.models.laboratory_complaints import _block_laboratory_complaint_delete
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_laboratory_complaint_delete(None, None, LaboratoryComplaint(**self._values()))


class AppendOnlyModelGuardTests(unittest.TestCase):
    def test_optocoupler_customer_report_evidence_is_append_only(self):
        models = (
            LaboratoryOptocouplerReportDelivery,
            LaboratoryOptocouplerReportArtifact,
            LaboratoryOptocouplerLegacySnapshotVerification,
            LaboratoryOptocouplerLegacyDeliveryArtifact,
            LaboratoryOptocouplerReportNotice,
            LaboratoryOptocouplerReportNoticeFollowUpEvent,
            LaboratoryOptocouplerReportDisputeQualityLink,
        )
        for model in models:
            with self.subTest(model=model.__name__):
                item = model()
                with self.assertRaisesRegex(ValueError, "cannot be updated"):
                    _block_opto_history_mutation(None, None, item)
                with self.assertRaisesRegex(ValueError, "cannot be deleted"):
                    _block_opto_history_delete(None, None, item)

    def test_customer_notice_follow_up_model_insert_requires_valid_event_and_aware_timestamps(self):
        from datetime import datetime, timedelta, timezone

        now = datetime.now(timezone.utc)
        opened = LaboratoryOptocouplerReportNoticeFollowUpEvent(
            event_type="opened", recorded_by=7, recorded_at=now,
            response_due_at=now + timedelta(days=5), evidence_reference=None,
            notes="Opened customer response tracking",
        )
        _validate_opto_report_notice_follow_up_event_insert(None, None, opened)
        for changes in (
            {"event_type": "unknown"},
            {"recorded_at": now + timedelta(days=1)},
            {"recorded_at": now.replace(tzinfo=None)},
            {"response_due_at": now.replace(tzinfo=None)},
            {"response_due_at": now},
            {"recorded_by": True},
            {"notes": "  "},
            {"evidence_reference": "unexpected"},
        ):
            item = LaboratoryOptocouplerReportNoticeFollowUpEvent(
                event_type="opened", recorded_by=7, recorded_at=now,
                response_due_at=now + timedelta(days=5), evidence_reference=None,
                notes="Opened customer response tracking",
            )
            for field, value in changes.items():
                setattr(item, field, value)
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    _validate_opto_report_notice_follow_up_event_insert(None, None, item)

        acknowledged = LaboratoryOptocouplerReportNoticeFollowUpEvent(
            event_type="acknowledged", recorded_by=7, recorded_at=now,
            response_due_at=None, evidence_reference="CUSTOMER-ACK-001",
            notes="Customer acknowledgement received and recorded",
        )
        _validate_opto_report_notice_follow_up_event_insert(None, None, acknowledged)
        acknowledged.evidence_reference = " "
        with self.assertRaises(ValueError):
            _validate_opto_report_notice_follow_up_event_insert(None, None, acknowledged)


    def test_customer_report_notice_model_insert_matches_exact_delivery_lineage(self):
        from datetime import datetime, timedelta, timezone

        original = {
            "report_id": 10, "recipient_name": "Customer QA",
            "recipient_email": "qa@example.com", "status": "superseded",
        }
        replacement = {
            "report_id": 11, "replaces_delivery_id": 20,
            "recipient_name": "customer qa", "recipient_email": "QA@example.com",
            "status": "approved", "supersedes_report_id": 10,
        }

        class Result:
            def __init__(self, row):
                self.row = row
            def mappings(self):
                return self
            def first(self):
                return self.row

        class Connection:
            def __init__(self, rows):
                self.rows = rows
            def execute(self, statement, params):
                return Result(self.rows.get(params["delivery_id"]))

        def supersession(**changes):
            values = dict(
                original_report_id=10, replacement_report_id=11,
                original_delivery_id=20, replacement_delivery_id=21,
                notice_type="superseded", channel="portal",
                recipient_name="Customer QA", recipient_email="qa@example.com",
                notified_at=datetime.now(timezone.utc),
                evidence_reference="NOTICE-001", notified_by=7,
            )
            values.update(changes)
            return LaboratoryOptocouplerReportNotice(**values)

        connection = Connection({20: original, 21: replacement})
        _validate_opto_report_notice_insert(None, connection, supersession())
        for changes, rows in (
            ({"recipient_name": "Other Customer"}, {20: original, 21: replacement}),
            ({"replacement_delivery_id": 22}, {20: original, 21: replacement}),
            ({"replacement_report_id": 12}, {20: original, 21: replacement}),
            ({"channel": "email", "recipient_email": None}, {20: original, 21: replacement}),
            ({"notified_at": datetime.now()}, {20: original, 21: replacement}),
            ({"notified_at": datetime.now(timezone.utc) + timedelta(days=1)}, {20: original, 21: replacement}),
            ({"created_at": datetime.now()}, {20: original, 21: replacement}),
            ({"created_at": datetime.now(timezone.utc) + timedelta(days=1)}, {20: original, 21: replacement}),
            ({"evidence_reference": "  "}, {20: original, 21: replacement}),
            ({}, {20: original, 21: {**replacement, "status": "draft"}}),
            ({}, {20: original, 21: {**replacement, "replaces_delivery_id": 99}}),
            ({}, {20: original, 21: {**replacement, "supersedes_report_id": 99}}),
        ):
            with self.subTest(changes=changes, rows=rows):
                with self.assertRaises(ValueError):
                    _validate_opto_report_notice_insert(
                        None, Connection(rows), supersession(**changes),
                    )

        recalled_original = {**original, "status": "recalled"}
        recall = LaboratoryOptocouplerReportNotice(
            original_report_id=10, replacement_report_id=None,
            original_delivery_id=20, replacement_delivery_id=None,
            notice_type="recalled", channel="portal",
            recipient_name="Customer QA", recipient_email="qa@example.com",
            notified_at=datetime.now(timezone.utc),
            evidence_reference="RECALL-001", notified_by=7,
        )
        _validate_opto_report_notice_insert(
            None, Connection({20: recalled_original}), recall,
        )
        with self.assertRaisesRegex(ValueError, "recalled original report"):
            _validate_opto_report_notice_insert(
                None, Connection({20: original}), recall,
            )

    def test_customer_notice_follow_up_sequence_is_enforced_at_model_layer(self):
        from datetime import datetime, timedelta, timezone

        now = datetime.now(timezone.utc)
        deadline = now + timedelta(days=2)

        class Result:
            def __init__(self, rows, parent=True):
                self._rows = rows
                self.parent = parent
            def mappings(self):
                return self
            def all(self):
                return self._rows
            def first(self):
                return {"id": 9} if self.parent else None

        class Connection:
            def __init__(self, rows, parent=True):
                self.rows = rows
                self.parent = parent
                self.statements = []
            def execute(self, statement, params):
                self.asserted_notice_id = params["notice_id"]
                self.statements.append(str(statement).lower())
                if "from laboratory_optocoupler_report_notices" in str(statement).lower():
                    return Result([], self.parent)
                return Result(self.rows)

        def event(kind, at, due=None):
            return LaboratoryOptocouplerReportNoticeFollowUpEvent(
                notice_id=9, event_type=kind, recorded_by=7, recorded_at=at,
                response_due_at=due,
                evidence_reference=None if kind == "opened" else "CUSTOMER-EVIDENCE-001",
                notes="Customer follow-up lifecycle evidence",
            )

        opened = {"event_type": "opened", "response_due_at": deadline, "recorded_at": now}
        valid_connection = Connection([])
        _validate_opto_report_notice_follow_up_sequence_insert(
            None, valid_connection, event("opened", now, deadline),
        )
        self.assertIn("for update", valid_connection.statements[0])
        with self.assertRaisesRegex(ValueError, "existing notice"):
            _validate_opto_report_notice_follow_up_sequence_insert(
                None, Connection([], parent=False), event("opened", now, deadline),
            )
        for kind in ("acknowledged", "disputed", "escalated"):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                _validate_opto_report_notice_follow_up_sequence_insert(
                    None, Connection([]), event(kind, now),
                )

        _validate_opto_report_notice_follow_up_sequence_insert(
            None, Connection([opened]), event("acknowledged", now + timedelta(hours=1)),
        )
        _validate_opto_report_notice_follow_up_sequence_insert(
            None, Connection([opened]), event("escalated", deadline),
        )
        with self.assertRaisesRegex(ValueError, "only be opened once"):
            _validate_opto_report_notice_follow_up_sequence_insert(
                None, Connection([opened]), event("opened", now + timedelta(hours=1), deadline),
            )
        with self.assertRaisesRegex(ValueError, "after its original deadline"):
            _validate_opto_report_notice_follow_up_sequence_insert(
                None, Connection([opened]), event("escalated", now + timedelta(hours=1)),
            )
        with self.assertRaisesRegex(ValueError, "terminal customer response"):
            _validate_opto_report_notice_follow_up_sequence_insert(
                None, Connection([opened, {
                    "event_type": "disputed", "response_due_at": None,
                    "recorded_at": now + timedelta(hours=1),
                }]), event("acknowledged", now + timedelta(hours=2)),
            )
        with self.assertRaisesRegex(ValueError, "recorded timeline"):
            _validate_opto_report_notice_follow_up_sequence_insert(
                None, Connection([opened]), event("acknowledged", now - timedelta(hours=1)),
            )

    def test_customer_dispute_quality_link_model_insert_requires_traceable_fields(self):
        from datetime import datetime, timedelta, timezone

        valid = LaboratoryOptocouplerReportDisputeQualityLink(
            follow_up_event_id=1, complaint_id=2, nonconformity_id=None,
            capa_action_id=None, linkage_reason="Verified matching complaint and quality records",
            linked_by=7, linked_at=datetime.now(timezone.utc),
        )
        class Result:
            def mappings(self):
                return self
            def first(self):
                return {
                    "event_type": "disputed", "notice_type": "recalled",
                    "complaint_status": "response_sent", "customer_id": 55,
                    "complaint_sample_id": 88, "complaint_report_code": "RPT-1",
                    "target_report_code": "RPT-1", "target_sample_id": 88,
                    "target_report_content": {"customer": {"id": 55}},
                }

        class Connection:
            def execute(self, statement, params):
                return Result()

        _validate_opto_report_dispute_quality_link_insert(None, Connection(), valid)
        for changes in (
            {"follow_up_event_id": True},
            {"complaint_id": 0},
            {"linked_by": False},
            {"nonconformity_id": True},
            {"capa_action_id": 4, "nonconformity_id": None},
            {"linkage_reason": "  "},
            {"linked_at": datetime.now()},
            {"linked_at": datetime.now(timezone.utc) + timedelta(days=1)},
        ):
            item = LaboratoryOptocouplerReportDisputeQualityLink(
                follow_up_event_id=1, complaint_id=2, nonconformity_id=3,
                capa_action_id=4, linkage_reason="Verified matching complaint and quality records",
                linked_by=7, linked_at=datetime.now(timezone.utc),
            )
            for field, value in changes.items():
                setattr(item, field, value)
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    _validate_opto_report_dispute_quality_link_insert(None, None, item)


    def test_customer_dispute_quality_link_model_insert_enforces_report_and_customer_lineage(self):
        from datetime import datetime, timezone

        class Result:
            def __init__(self, row):
                self.row = row
            def mappings(self):
                return self
            def first(self):
                return self.row

        class Connection:
            def __init__(self, row):
                self.row = row
            def execute(self, statement, params):
                return Result(self.row)

        baseline = {
            "event_type": "disputed", "notice_type": "recalled",
            "complaint_status": "response_sent", "customer_id": 55,
            "complaint_sample_id": 88, "complaint_report_code": "RPT-1",
            "target_report_code": "RPT-1", "target_sample_id": 88,
            "target_report_content": {"customer": {"id": 55}},
        }
        def link(**changes):
            values = dict(
                follow_up_event_id=1, complaint_id=2, nonconformity_id=None,
                capa_action_id=None,
                linkage_reason="Verified matching complaint and quality records",
                linked_by=7, linked_at=datetime.now(timezone.utc),
            )
            values.update(changes)
            return LaboratoryOptocouplerReportDisputeQualityLink(**values)

        _validate_opto_report_dispute_quality_link_insert(None, Connection(baseline), link())
        invalid_rows = (
            {"event_type": "acknowledged"},
            {"complaint_status": "closed"},
            {"complaint_report_code": "OTHER"},
            {"customer_id": 56},
            {"target_report_content": {"customer": {"id": True}}},
            {"complaint_sample_id": 99},
        )
        for changes in invalid_rows:
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    _validate_opto_report_dispute_quality_link_insert(
                        None, Connection({**baseline, **changes}), link(),
                    )


        class QualityConnection:
            def __init__(self, nc_row, capa_row):
                self.nc_row = nc_row
                self.capa_row = capa_row
            def execute(self, statement, params):
                if "nonconformity_id" in params:
                    return Result(self.nc_row)
                if "capa_action_id" in params:
                    return Result(self.capa_row)
                return Result(baseline)

        linked = link(nonconformity_id=3, capa_action_id=4)
        _validate_opto_report_dispute_quality_link_insert(
            None,
            QualityConnection(
                {"sample_id": 88, "status": "open"},
                {"nonconformity_id": 3},
            ),
            linked,
        )
        for nc_row, capa_row in (
            ({"sample_id": 99, "status": "open"}, {"nonconformity_id": 3}),
            ({"sample_id": 88, "status": "closed"}, {"nonconformity_id": 3}),
            ({"sample_id": 88, "status": "open"}, {"nonconformity_id": 9}),
            ({"sample_id": 88, "status": "open"}, None),
            (None, {"nonconformity_id": 3}),
        ):
            with self.subTest(nc_row=nc_row, capa_row=capa_row):
                with self.assertRaises(ValueError):
                    _validate_opto_report_dispute_quality_link_insert(
                        None, QualityConnection(nc_row, capa_row), linked,
                    )


    def test_laboratory_data_correction_requires_one_independent_review_transition(self):
        from datetime import datetime, timezone

        def pending():
            item = LaboratoryOptocouplerDataCorrection(
                requested_by=7, status="pending", reviewed_by=None,
                reviewed_at=None, review_notes=None,
                reason="source transcription correction",
            )
            for field, value in {
                "status": "pending", "reviewed_by": None,
                "reviewed_at": None, "review_notes": None,
                "requested_by": 7, "reason": "source transcription correction",
            }.items():
                set_committed_value(item, field, value)
            return item

        approved = pending()
        approved.status = "approved"
        approved.reviewed_by = 8
        approved.reviewed_at = datetime.now(timezone.utc)
        approved.review_notes = "Evidence independently verified"
        _guard_data_correction_update(None, None, approved)

        invalid = pending()
        invalid.status = "approved"
        invalid.reviewed_by = 7
        invalid.reviewed_at = datetime.now(timezone.utc)
        invalid.review_notes = "Reviewed"
        with self.assertRaisesRegex(ValueError, "independent reviewer"):
            _guard_data_correction_update(None, None, invalid)

        invalid = pending()
        invalid.reviewed_by = 8
        invalid.reviewed_at = datetime.now(timezone.utc)
        invalid.review_notes = "Reviewed"
        with self.assertRaisesRegex(ValueError, "only with a status transition"):
            _guard_data_correction_update(None, None, invalid)

        invalid = pending()
        invalid.status = "closed"
        invalid.reviewed_by = 8
        invalid.reviewed_at = datetime.now(timezone.utc)
        invalid.review_notes = "Reviewed"
        with self.assertRaisesRegex(ValueError, "pending -> approved/rejected"):
            _guard_data_correction_update(None, None, invalid)

        invalid = pending()
        invalid.status = "rejected"
        invalid.reviewed_by = 8
        invalid.reviewed_at = datetime.now(timezone.utc)
        invalid.review_notes = "Reviewed"
        invalid.reason = "rewritten evidence"
        with self.assertRaisesRegex(ValueError, "immutable"):
            _guard_data_correction_update(None, None, invalid)

    def test_equipment_calibration_check_and_maintenance_are_append_only(self):
        for item in (EquipmentCalibration(), EquipmentCheck(), EquipmentMaintenance()):
            with self.assertRaisesRegex(ValueError, "append-only"):
                _block_equipment_evidence_update(None, None, item)
            with self.assertRaisesRegex(ValueError, "cannot be deleted"):
                _block_equipment_evidence_delete(None, None, item)

    def test_raw_data_and_correction_updates_are_rejected(self):
        for item in (RawDataRecord(), DataCorrection()):
            with self.assertRaisesRegex(ValueError, "append-only"):
                _block_append_only_update(None, None, item)

    def test_generic_report_snapshot_is_immutable_after_creation(self):
        from datetime import datetime, timezone

        report = Report(status="draft", approved_by=None, approved_at=None, content={"source_snapshot": {"task": {"id": 1}}})
        set_committed_value(report, "status", "draft")
        set_committed_value(report, "approved_by", None)
        set_committed_value(report, "approved_at", None)
        set_committed_value(report, "content", report.content)
        report.status = "approved"
        report.approved_by = 99
        report.approved_at = datetime.now(timezone.utc)
        _protect_report_snapshot_update(None, None, report)

        report.content = {"source_snapshot": {"task": {"id": 2}}}
        with self.assertRaisesRegex(ValueError, "immutable"):
            _protect_report_snapshot_update(None, None, report)

    def test_generic_report_codes_are_unique_per_revision(self):
        constraints = {
            tuple(column.name for column in constraint.columns)
            for constraint in Report.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("report_code", "version"), constraints)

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
        item = NonconformityEvidence(
            id=7, nonconformity_id=3, uploaded_by=9,
            original_filename="proof.pdf", sha256="a" * 64,
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        set_committed_value(item, "event_id", None)
        item.event_id = 12

        class Result:
            def mappings(self): return self
            def first(self):
                return {
                    "nonconformity_id": 3, "event_type": "evidence_uploaded",
                    "actor_id": 9,
                    "details": {"evidence_id": 7, "filename": "proof.pdf", "sha256": "a" * 64},
                }
        class Connection:
            def execute(self, *args, **kwargs): return Result()

        _block_append_only_update(None, Connection(), item)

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

    def test_sample_disposition_completion_events_are_allowed_in_timeline(self):
        from types import SimpleNamespace

        class MappingResult:
            def mappings(self):
                return self
            def first(self):
                return {"created_by": 7}

        class Connection:
            def execute(self, statement, params):
                self.params = params
                return MappingResult()

        allowed = (
            "sample_returned", "sample_destroyed",
            "sample_aliquot_returned", "sample_aliquot_destroyed",
        )
        for event_type in allowed:
            with self.subTest(event_type=event_type):
                item = SimpleNamespace(
                    sample_id=5, actor_user_id=9, event_type=event_type,
                    location="Lab", notes="Disposition completed",
                    occurred_at=datetime.now(timezone.utc),
                )
                _validate_sample_event_insert(None, Connection(), item)
                self.assertEqual(item.event_type, event_type)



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


    def test_failure_analysis_history_actor_foreign_keys_restrict_user_deletion(self):
        from app.models.semiconductor_quality import (
            ICFailureAnalysisEvent,
            ICFailureAnalysisEvidence,
            ICFailureAnalysisAttachment,
        )
        checks = (
            (ICFailureAnalysisEvent, "actor_user_id"),
            (ICFailureAnalysisEvidence, "linked_by"),
            (ICFailureAnalysisAttachment, "uploaded_by"),
        )
        for model, column_name in checks:
            with self.subTest(model=model.__name__, column=column_name):
                foreign_key = next(
                    fk for fk in model.__table__.foreign_keys
                    if fk.parent.name == column_name
                )
                self.assertEqual(foreign_key.ondelete, "RESTRICT")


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
        from datetime import datetime, timezone

        item = CAPADueDateExtension(
            status="pending", requested_by=8,
            reviewed_by=None, reviewed_at=None, review_notes=None,
        )
        set_committed_value(item, "status", "pending")
        set_committed_value(item, "requested_by", 8)
        set_committed_value(item, "reviewed_by", None)
        set_committed_value(item, "reviewed_at", None)
        set_committed_value(item, "review_notes", None)
        item.status = "approved"
        item.reviewed_by = 9
        item.reviewed_at = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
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


    def test_laboratory_complaint_events_are_append_only(self):
        from app.models.laboratory_complaints import (
            LaboratoryComplaintEvent,
            _block_complaint_event_mutation,
            _block_complaint_event_delete,
        )
        item = LaboratoryComplaintEvent()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_complaint_event_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_complaint_event_delete(None, None, item)

    def test_complaint_event_foreign_key_restricts_complaint_deletion(self):
        from app.models.laboratory_complaints import LaboratoryComplaintEvent
        foreign_key = next(
            fk for fk in LaboratoryComplaintEvent.__table__.foreign_keys
            if fk.parent.name == "complaint_id"
        )
        self.assertEqual(foreign_key.ondelete, "RESTRICT")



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


    def test_import_batch_evidence_is_frozen_except_one_preview_to_commit_transition(self):
        from datetime import datetime, timezone
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.optocoupler import (
            LaboratoryOptocouplerImportBatch,
            _guard_opto_import_batch_update,
            _block_opto_import_batch_delete,
        )

        def pending_batch():
            item = LaboratoryOptocouplerImportBatch(
                status="previewed", original_filename="export.csv",
                committed_by=None, committed_at=None, sha256="a" * 64,
                raw_file_data=b"original", parsed_rows=[{"source_row": 2}],
            )
            for field, value in {
                "status": "previewed", "original_filename": "export.csv",
                "committed_by": None, "committed_at": None,
                "sha256": "a" * 64, "raw_file_data": b"original",
                "parsed_rows": [{"source_row": 2}],
            }.items():
                set_committed_value(item, field, value)
            return item

        approved = pending_batch()
        approved.status = "committed"
        approved.committed_by = 9
        approved.committed_at = datetime.now(timezone.utc)
        _guard_opto_import_batch_update(None, None, approved)

        tampered = pending_batch()
        tampered.raw_file_data = b"changed"
        with self.assertRaisesRegex(ValueError, "updates require previewed -> committed"):
            _guard_opto_import_batch_update(None, None, tampered)

        tampered = pending_batch()
        tampered.status = "committed"
        tampered.committed_by = 9
        tampered.committed_at = datetime.now(timezone.utc)
        tampered.sha256 = "b" * 64
        with self.assertRaisesRegex(ValueError, "source evidence is immutable"):
            _guard_opto_import_batch_update(None, None, tampered)

        invalid = pending_batch()
        invalid.status = "previewed"
        invalid.committed_by = 9
        invalid.committed_at = datetime.now(timezone.utc)
        with self.assertRaisesRegex(ValueError, "updates require previewed -> committed"):
            _guard_opto_import_batch_update(None, None, invalid)

        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_opto_import_batch_delete(None, None, pending_batch())


    def test_imported_observation_source_row_is_unique_per_batch(self):
        from app.models.optocoupler import LaboratoryOptocouplerTestRecord

        index = next(
            item for item in LaboratoryOptocouplerTestRecord.__table__.indexes
            if item.name == "uq_lab_opto_import_batch_source_row"
        )
        self.assertTrue(index.unique)
        self.assertEqual(
            tuple(column.name for column in index.columns),
            ("import_batch_id", "source_file_row"),
        )
        predicate = str(index.dialect_options["postgresql"]["where"])
        self.assertIn("import_batch_id IS NOT NULL", predicate)
        self.assertIn("source_file_row IS NOT NULL", predicate)


    def test_laboratory_opto_retest_rejects_same_original_and_retest_record(self):
        from sqlalchemy import CheckConstraint
        from app.models.optocoupler import LaboratoryOptocouplerRetest
        checks = [
            item for item in LaboratoryOptocouplerRetest.__table__.constraints
            if isinstance(item, CheckConstraint)
        ]
        self.assertTrue(any(
            item.name == "ck_lab_opto_retest_not_self"
            and str(item.sqltext) == "original_test_record_id != retest_test_record_id"
            for item in checks
        ))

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


    def test_laboratory_opto_history_actor_foreign_keys_restrict_user_deletion(self):
        from app.models.optocoupler import (
            LaboratoryOptocouplerTestRecord,
            LaboratoryOptocouplerReport,
            LaboratoryOptocouplerReportDelivery,
            LaboratoryOptocouplerDataCorrection,
            LaboratoryOptocouplerReportNotice,
            LaboratoryOptocouplerImportTemplate,
            LaboratoryOptocouplerRetest,
            LaboratoryOptocouplerImportBatch,
        )
        checks = (
            (LaboratoryOptocouplerTestRecord, "recorded_by"),
            (LaboratoryOptocouplerReport, "created_by"),
            (LaboratoryOptocouplerReport, "technical_reviewed_by"),
            (LaboratoryOptocouplerReport, "approved_by"),
            (LaboratoryOptocouplerReportDelivery, "delivered_by"),
            (LaboratoryOptocouplerDataCorrection, "requested_by"),
            (LaboratoryOptocouplerDataCorrection, "reviewed_by"),
            (LaboratoryOptocouplerReportNotice, "notified_by"),
            (LaboratoryOptocouplerImportTemplate, "created_by"),
            (LaboratoryOptocouplerImportTemplate, "activated_by"),
            (LaboratoryOptocouplerRetest, "initiated_by"),
            (LaboratoryOptocouplerImportBatch, "imported_by"),
            (LaboratoryOptocouplerImportBatch, "committed_by"),
        )
        for model, column_name in checks:
            with self.subTest(model=model.__name__, column=column_name):
                foreign_key = next(
                    fk for fk in model.__table__.foreign_keys
                    if fk.parent.name == column_name
                )
                self.assertEqual(foreign_key.ondelete, "RESTRICT")


    def test_laboratory_report_status_transitions_are_enforced_at_model_layer(self):
        from datetime import datetime, timezone
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.optocoupler import (
            LaboratoryOptocouplerReport,
            _guard_laboratory_opto_report_update,
        )

        now = datetime.now(timezone.utc)

        def transition(old_status, new_status, **changes):
            report = LaboratoryOptocouplerReport()
            set_committed_value(report, "created_by", 1)
            baseline = {
                "status": old_status,
                "technical_reviewed_by": 2,
                "technical_reviewed_at": now,
                "approved_by": 3,
                "approved_at": now,
                "revision_reason": None,
                "recall_reason": None,
            }
            for field, value in baseline.items():
                set_committed_value(report, field, value)
            report.status = new_status
            for field, value in changes.items():
                setattr(report, field, value)
            _guard_laboratory_opto_report_update(None, None, report)

        valid = (
            ("draft", "technical_review", {}),
            ("technical_review", "draft", {"revision_reason": "Please correct the report"}),
            ("technical_review", "technically_reviewed", {
                "technical_reviewed_by": 4, "technical_reviewed_at": now,
            }),
            ("technically_reviewed", "approved", {"approved_by": 5, "approved_at": now}),
            ("approved", "superseded", {}),
            ("approved", "recalled", {"recall_reason": "Customer data integrity concern"}),
            ("superseded", "recalled", {"recall_reason": "Customer data integrity concern"}),
        )
        for old_status, new_status, changes in valid:
            with self.subTest(old=old_status, new=new_status):
                transition(old_status, new_status, **changes)

        invalid = (
            ("approved", "draft", {}),
            ("approved", "technical_review", {}),
            ("recalled", "approved", {}),
            ("superseded", "draft", {}),
            ("draft", "approved", {"approved_by": 5, "approved_at": now}),
            ("technically_reviewed", "approved", {"approved_by": 1, "approved_at": now}),
            ("technical_review", "technically_reviewed", {
                "technical_reviewed_by": 1, "technical_reviewed_at": now,
            }),
            ("approved", "recalled", {"recall_reason": "bad"}),
        )
        for old_status, new_status, changes in invalid:
            with self.subTest(old=old_status, new=new_status):
                with self.assertRaises(ValueError):
                    transition(old_status, new_status, **changes)

        report = LaboratoryOptocouplerReport(created_by=1)
        set_committed_value(report, "status", "approved")
        set_committed_value(report, "approved_by", 5)
        set_committed_value(report, "approved_at", now)
        report.approved_by = 6
        with self.assertRaisesRegex(ValueError, "only with a valid status transition"):
            _guard_laboratory_opto_report_update(None, None, report)


    def test_draft_revision_allows_only_sealed_scope_reassessment(self):
        from app.api.laboratory_opto_reports import _seal_report_content
        from app.models.optocoupler import (
            LaboratoryOptocouplerReport,
            _guard_laboratory_opto_report_update,
        )

        previous = {
            "observations": [{"record_id": 11, "measured_value": 42.0, "verdict": "fail"}],
            "technical_scope_assessment": {
                "assessment_status": "pending",
                "observations": [{"record_id": 11, "reassessment_required": True}],
            },
        }
        _seal_report_content(previous)
        # Model a row loaded from the database; constructor-assigned fields on a
        # transient instance remain dirty and are not part of a real UPDATE event.
        report = LaboratoryOptocouplerReport()
        set_committed_value(report, "id", 10)
        set_committed_value(report, "created_by", 1)
        set_committed_value(report, "status", "draft")
        set_committed_value(report, "supersedes_report_id", 9)
        set_committed_value(report, "content", previous)

        class FakeResult:
            def mappings(self):
                return self

            def first(self):
                return {
                    "content": previous,
                    "status": "draft",
                    "supersedes_report_id": 9,
                }

        class FakeConnection:
            def execute(self, statement, parameters):
                return FakeResult()

        connection = FakeConnection()
        reassessed = {
            "observations": [{"record_id": 11, "measured_value": 42.0, "verdict": "fail"}],
            "technical_scope_assessment": {
                "assessment_status": "reassessed",
                "observations": [{
                    "record_id": 11, "reassessment_required": False,
                    "covered": True, "matched_scopes": [{"scope_code": "OPTO-CTR"}],
                }],
            },
        }
        _seal_report_content(reassessed)
        report.content = reassessed
        _guard_laboratory_opto_report_update(None, connection, report)

        tampered = {
            "observations": [{"record_id": 11, "measured_value": 43.0, "verdict": "fail"}],
            "technical_scope_assessment": {
                "assessment_status": "reassessed",
                "observations": [{"record_id": 11, "reassessment_required": False}],
            },
        }
        _seal_report_content(tampered)
        report.content = tampered
        with self.assertRaisesRegex(ValueError, "only with a valid status transition"):
            _guard_laboratory_opto_report_update(None, connection, report)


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


class OptocouplerImportTemplateProtectionTests(unittest.TestCase):
    def test_template_mapping_and_identity_are_immutable_during_activation(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.optocoupler import (
            LaboratoryOptocouplerImportTemplate,
            _guard_import_template_update,
        )
        template = LaboratoryOptocouplerImportTemplate(
            status="inactive", activated_by=3, activated_at=None,
            column_mapping={"unit_identifier": "Serial", "parameter_code": "Item"},
        )
        for field, value in (
            ("template_code", "tampered"),
            ("version", 99),
            ("column_mapping", {"unit_identifier": "Changed"}),
            ("source_system", "tampered"),
        ):
            candidate = LaboratoryOptocouplerImportTemplate(
                status="inactive", activated_by=3, activated_at=None,
                column_mapping={"unit_identifier": "Serial", "parameter_code": "Item"},
            )
            set_committed_value(candidate, field, getattr(candidate, field, None))
            setattr(candidate, field, value)
            with self.subTest(field=field):
                with self.assertRaisesRegex(ValueError, "versioned mapping is immutable"):
                    _guard_import_template_update(None, None, candidate)

        set_committed_value(template, "status", "inactive")
        set_committed_value(template, "activated_by", 3)
        set_committed_value(template, "activated_at", None)
        set_committed_value(template, "column_mapping", template.column_mapping)
        template.status = "active"
        template.activated_by = 8
        from datetime import datetime, timezone
        template.activated_at = datetime.now(timezone.utc)
        _guard_import_template_update(None, None, template)

    def test_template_activation_requires_a_single_attributed_transition_and_cannot_be_deleted(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.optocoupler import (
            LaboratoryOptocouplerImportTemplate,
            _guard_import_template_update,
            _block_import_template_delete,
        )
        invalid = LaboratoryOptocouplerImportTemplate(status="inactive")
        set_committed_value(invalid, "status", "inactive")
        invalid.status = "active"
        with self.assertRaisesRegex(ValueError, "actor and activation timestamp"):
            _guard_import_template_update(None, None, invalid)

        unchanged = LaboratoryOptocouplerImportTemplate(status="active")
        unchanged.name = "mutated"
        with self.assertRaisesRegex(ValueError, "versioned mapping is immutable"):
            _guard_import_template_update(None, None, unchanged)

        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_import_template_delete(None, None, LaboratoryOptocouplerImportTemplate())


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
        from datetime import datetime, timezone
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.semiconductor_quality import (
            ICReliabilityReport,
            _guard_reliability_report_update,
            _block_semiconductor_evidence_delete,
        )
        report = ICReliabilityReport(
            id=101, report_code="REL-APPEND-101", version=1, study_id=9,
            status="draft", content={"result": "original"}, created_by=7,
        )
        for column in report.__table__.columns:
            set_committed_value(report, column.key, getattr(report, column.key))
        report.status = "technical_reviewed"
        report.technical_reviewed_by = 8
        report.technical_reviewed_at = datetime(2026, 12, 10, tzinfo=timezone.utc)
        _guard_reliability_report_update(None, None, report)

        for column in report.__table__.columns:
            set_committed_value(report, column.key, getattr(report, column.key))
        report.status = "approved"
        report.approved_by = 9
        report.approved_at = datetime(2026, 12, 11, tzinfo=timezone.utc)
        _guard_reliability_report_update(None, None, report)

        for column in report.__table__.columns:
            set_committed_value(report, column.key, getattr(report, column.key))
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


class SampleAndCalibrationWorkflowProtectionTests(unittest.TestCase):
    def test_sample_aliquot_allows_only_approval_and_disposition_transitions(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.core import SampleAliquot, _guard_sample_aliquot_update
        item = SampleAliquot()
        set_committed_value(item, "status", "draft")
        set_committed_value(item, "prepared_by", 7)
        item.status = "available"
        item.approved_by = 8
        item.approved_at = datetime.now(timezone.utc)
        _guard_sample_aliquot_update(None, None, item)

        returned = SampleAliquot()
        set_committed_value(returned, "status", "available")
        returned.status = "returned"
        _guard_sample_aliquot_update(None, None, returned)

        altered = SampleAliquot()
        altered.purpose = "changed after approval"
        with self.assertRaisesRegex(ValueError, "controlled history"):
            _guard_sample_aliquot_update(None, None, altered)

        invalid = SampleAliquot()
        set_committed_value(invalid, "status", "returned")
        invalid.status = "available"
        with self.assertRaisesRegex(ValueError, "invalid status transition"):
            _guard_sample_aliquot_update(None, None, invalid)

    def test_retention_plan_allows_activation_and_supersession_only(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.core import SampleRetentionPlan, _guard_sample_retention_plan_update
        item = SampleRetentionPlan()
        set_committed_value(item, "status", "draft")
        set_committed_value(item, "created_by", 7)
        set_committed_value(item, "approved_by", None)
        set_committed_value(item, "approved_at", None)
        item.status = "active"
        item.approved_by = 8
        item.approved_at = datetime.now(timezone.utc)
        _guard_sample_retention_plan_update(None, None, item)

        previous = SampleRetentionPlan()
        set_committed_value(previous, "status", "active")
        previous.status = "superseded"
        _guard_sample_retention_plan_update(None, None, previous)

        tampered = SampleRetentionPlan()
        tampered.storage_conditions = "changed"
        with self.assertRaisesRegex(ValueError, "controlled history"):
            _guard_sample_retention_plan_update(None, None, tampered)

        invalid = SampleRetentionPlan()
        set_committed_value(invalid, "status", "active")
        invalid.status = "draft"
        with self.assertRaisesRegex(ValueError, "invalid status transition"):
            _guard_sample_retention_plan_update(None, None, invalid)

    def test_retention_release_model_guard_requires_independent_provenance(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.core import SampleRetentionPlan, _guard_sample_retention_plan_update

        requested = SampleRetentionPlan()
        committed = {
            "status": "active", "created_by": 7, "approved_by": 8,
            "release_requested_by": None, "release_requested_at": None,
            "release_request_reason": None, "release_request_evidence": None,
        }
        for field, value in committed.items():
            set_committed_value(requested, field, value)
        requested.status = "release_requested"
        requested.release_requested_by = 9
        requested.release_requested_at = datetime.now(timezone.utc)
        requested.release_request_reason = "Retention period completed"
        requested.release_request_evidence = "release-request-2026-01"
        _guard_sample_retention_plan_update(None, None, requested)

        released = SampleRetentionPlan()
        committed_release = {
            "status": "release_requested", "created_by": 7, "approved_by": 8,
            "release_requested_by": 9, "released_by": None, "released_at": None,
            "release_approval_evidence": None,
        }
        for field, value in committed_release.items():
            set_committed_value(released, field, value)
        released.status = "released"
        released.released_by = 10
        released.released_at = datetime.now(timezone.utc)
        released.release_approval_evidence = "independent-release-approval"
        _guard_sample_retention_plan_update(None, None, released)

        invalid = SampleRetentionPlan()
        for field, value in committed_release.items():
            set_committed_value(invalid, field, value)
        invalid.status = "released"
        invalid.released_by = 9
        invalid.released_at = datetime.now(timezone.utc)
        invalid.release_approval_evidence = "release approval"
        with self.assertRaisesRegex(ValueError, "independent approver"):
            _guard_sample_retention_plan_update(None, None, invalid)

        missing_evidence = SampleRetentionPlan()
        for field, value in committed_release.items():
            set_committed_value(missing_evidence, field, value)
        missing_evidence.status = "released"
        missing_evidence.released_by = 10
        missing_evidence.released_at = datetime.now(timezone.utc)
        missing_evidence.release_approval_evidence = " "
        with self.assertRaisesRegex(ValueError, "independent approver"):
            _guard_sample_retention_plan_update(None, None, missing_evidence)

    def test_disposition_allows_request_approval_and_completion_only(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.core import SampleDisposition, _guard_sample_disposition_update
        item = SampleDisposition()
        set_committed_value(item, "status", "requested")
        item.status = "approved"
        item.approved_by = 8
        _guard_sample_disposition_update(None, None, item)

        completed = SampleDisposition(
            action="destroy", requested_by=7, approved_by=8, witness_user_id=10,
            completed_by=9, completed_at=datetime.now(timezone.utc),
            completion_evidence="signed handover",
        )
        for field, value in (("status", "approved"), ("action", "destroy"),
                             ("requested_by", 7), ("approved_by", 8),
                             ("witness_user_id", 10), ("completed_by", None),
                             ("completed_at", None), ("completion_evidence", None)):
            set_committed_value(completed, field, value)
        completed.status = "completed"
        completed.completed_by = 9
        completed.completed_at = datetime.now(timezone.utc)
        completed.completion_evidence = "signed handover"
        _guard_sample_disposition_update(None, None, completed)

        tampered = SampleDisposition()
        tampered.reason = "rewritten reason"
        with self.assertRaisesRegex(ValueError, "controlled history"):
            _guard_sample_disposition_update(None, None, tampered)

        invalid = SampleDisposition()
        set_committed_value(invalid, "status", "completed")
        invalid.status = "approved"
        with self.assertRaisesRegex(ValueError, "invalid status transition"):
            _guard_sample_disposition_update(None, None, invalid)

    def test_calibration_impact_assessment_and_report_action_are_controlled(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.core import (
            EquipmentCalibrationImpactAssessment,
            EquipmentCalibrationImpactReportAction,
            _guard_calibration_impact_assessment_update,
            _guard_calibration_impact_report_action_update,
        )
        from datetime import datetime, timezone
        assessment = EquipmentCalibrationImpactAssessment()
        set_committed_value(assessment, "status", "pending")
        set_committed_value(assessment, "created_by", 7)
        assessment.status = "reviewed"
        assessment.disposition = "no_impact"
        assessment.review_notes = "Reviewed the affected records and calibration certificate evidence"
        assessment.reviewed_by = 8
        assessment.reviewed_at = datetime.now(timezone.utc)
        _guard_calibration_impact_assessment_update(None, None, assessment)

        assessment.candidate_test_record_ids = [999]
        with self.assertRaisesRegex(ValueError, "controlled history"):
            _guard_calibration_impact_assessment_update(None, None, assessment)

        action = EquipmentCalibrationImpactReportAction()
        set_committed_value(action, "status", "planned")
        set_committed_value(action, "created_by", 7)
        set_committed_value(action, "action_type", "no_action")
        action.status = "completed"
        action.evidence_reference = "controlled evidence ref"
        action.completed_by = 9
        action.completed_at = datetime.now(timezone.utc)
        _guard_calibration_impact_report_action_update(None, None, action)

        action.rationale = "rewritten rationale"
        with self.assertRaisesRegex(ValueError, "controlled history"):
            _guard_calibration_impact_report_action_update(None, None, action)

        revision = EquipmentCalibrationImpactReportAction()
        set_committed_value(revision, "status", "planned")
        set_committed_value(revision, "created_by", 7)
        set_committed_value(revision, "action_type", "revise")
        revision.status = "completed"
        revision.evidence_reference = "replacement report delivered"
        revision.completed_by = 9
        revision.completed_at = datetime.now(timezone.utc)
        with self.assertRaisesRegex(ValueError, "requires a replacement report"):
            _guard_calibration_impact_report_action_update(None, None, revision)

    def test_sample_and_calibration_workflow_history_cannot_be_deleted(self):
        from app.models.core import (
            SampleAliquot, SampleRetentionPlan, SampleDisposition,
            EquipmentCalibrationImpactAssessment, EquipmentCalibrationImpactReportAction,
            _block_sample_workflow_delete,
        )
        for model in (
            SampleAliquot, SampleRetentionPlan, SampleDisposition,
            EquipmentCalibrationImpactAssessment, EquipmentCalibrationImpactReportAction,
        ):
            with self.subTest(model=model.__name__):
                with self.assertRaisesRegex(ValueError, "cannot be deleted"):
                    _block_sample_workflow_delete(None, None, model())



    def test_sample_and_calibration_workflow_source_foreign_keys_restrict_delete(self):
        from app.models.core import (
            SampleAliquot, SampleRetentionPlan, SampleDisposition,
            EquipmentCalibrationImpactAssessment, EquipmentCalibrationImpactReportAction,
            EquipmentCalibrationReportRestriction, EquipmentCalibrationReportRestrictionNotice,
            EquipmentCalibrationImpactNonconformity,
        )
        from app.models.optocoupler import EquipmentCalibrationRetestWorkItem
        checks = (
            (SampleAliquot, "sample_id"),
            (SampleAliquot, "preparation_method_document_id"),
            (SampleRetentionPlan, "sample_id"),
            (SampleRetentionPlan, "aliquot_id"),
            (SampleDisposition, "sample_id"),
            (SampleDisposition, "aliquot_id"),
            (EquipmentCalibrationImpactAssessment, "equipment_id"),
            (EquipmentCalibrationImpactAssessment, "calibration_id"),
            (EquipmentCalibrationImpactReportAction, "assessment_id"),
            (EquipmentCalibrationImpactReportAction, "report_id"),
            (EquipmentCalibrationImpactReportAction, "replacement_report_id"),
            (EquipmentCalibrationReportRestriction, "report_action_id"),
            (EquipmentCalibrationReportRestriction, "report_id"),
            (EquipmentCalibrationReportRestrictionNotice, "restriction_id"),
            (EquipmentCalibrationReportRestrictionNotice, "original_delivery_id"),
            (EquipmentCalibrationImpactNonconformity, "assessment_id"),
            (EquipmentCalibrationImpactNonconformity, "nonconformity_id"),
        (EquipmentCalibrationRetestWorkItem, "report_action_id"),
        (EquipmentCalibrationRetestWorkItem, "assessment_id"),
        (EquipmentCalibrationRetestWorkItem, "report_id"),
        (EquipmentCalibrationRetestWorkItem, "original_test_record_id"),
        (EquipmentCalibrationRetestWorkItem, "retest_test_record_id"),
        (EquipmentCalibrationRetestWorkItem, "import_batch_id"),
        (EquipmentCalibrationRetestWorkItem, "assigned_to"),
        (EquipmentCalibrationRetestWorkItem, "created_by"),
        (EquipmentCalibrationRetestWorkItem, "reviewed_by"),
        (EquipmentCalibrationRetestWorkItem, "completed_by"),
        )
        for model, column_name in checks:
            with self.subTest(model=model.__name__, column=column_name):
                foreign_key = next(
                    fk for fk in model.__table__.foreign_keys
                    if fk.parent.name == column_name
                )
                self.assertEqual(foreign_key.ondelete, "RESTRICT")


    def test_calibration_retest_work_item_has_only_controlled_transitions(self):
        from datetime import datetime, timezone
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.optocoupler import (
            EquipmentCalibrationRetestWorkItem,
            _guard_calibration_retest_work_item_update,
            _block_calibration_retest_work_item_delete,
        )
        item = EquipmentCalibrationRetestWorkItem()
        set_committed_value(item, "status", "assigned")
        item.status = "result_imported"
        item.retest_test_record_id = 12
        item.import_batch_id = 13
        _guard_calibration_retest_work_item_update(None, None, item)

        reviewed = EquipmentCalibrationRetestWorkItem()
        set_committed_value(reviewed, "status", "result_imported")
        set_committed_value(reviewed, "created_by", 7)
        set_committed_value(reviewed, "assigned_to", 8)
        reviewed.status = "reviewed"
        reviewed.reviewed_by = 14
        reviewed.reviewed_at = datetime.now(timezone.utc)
        reviewed.review_notes = "Independent review"
        _guard_calibration_retest_work_item_update(None, None, reviewed)

        tampered = EquipmentCalibrationRetestWorkItem()
        tampered.reason = "rewritten retest reason"
        with self.assertRaisesRegex(ValueError, "history can only change"):
            _guard_calibration_retest_work_item_update(None, None, tampered)

        invalid = EquipmentCalibrationRetestWorkItem()
        set_committed_value(invalid, "status", "reviewed")
        invalid.status = "assigned"
        with self.assertRaisesRegex(ValueError, "invalid status transition"):
            _guard_calibration_retest_work_item_update(None, None, invalid)

        bad_attachment = EquipmentCalibrationRetestWorkItem()
        set_committed_value(bad_attachment, "status", "assigned")
        set_committed_value(bad_attachment, "original_test_record_id", 11)
        bad_attachment.status = "result_imported"
        bad_attachment.retest_test_record_id = True
        bad_attachment.import_batch_id = 13
        with self.assertRaisesRegex(ValueError, "distinct positive result"):
            _guard_calibration_retest_work_item_update(None, None, bad_attachment)

        bad_review = EquipmentCalibrationRetestWorkItem()
        set_committed_value(bad_review, "status", "result_imported")
        set_committed_value(bad_review, "created_by", 7)
        set_committed_value(bad_review, "assigned_to", 8)
        bad_review.status = "reviewed"
        bad_review.reviewed_by = 8
        bad_review.reviewed_at = datetime.now(timezone.utc)
        bad_review.review_notes = "Independent review"
        with self.assertRaisesRegex(ValueError, "independent reviewer"):
            _guard_calibration_retest_work_item_update(None, None, bad_review)

        bad_closure = EquipmentCalibrationRetestWorkItem()
        set_committed_value(bad_closure, "status", "reviewed")
        set_committed_value(bad_closure, "created_by", 7)
        set_committed_value(bad_closure, "assigned_to", 8)
        set_committed_value(bad_closure, "reviewed_by", 9)
        bad_closure.status = "completed"
        bad_closure.completed_by = 9
        bad_closure.completed_at = datetime.now(timezone.utc)
        with self.assertRaisesRegex(ValueError, "third-party actor"):
            _guard_calibration_retest_work_item_update(None, None, bad_closure)

        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_calibration_retest_work_item_delete(None, None, item)


    def test_calibration_retest_model_guard_checks_cross_record_provenance(self):
        from app.models.optocoupler import (
            EquipmentCalibrationRetestWorkItem,
            _guard_calibration_retest_work_item_update,
        )

        class NoMatchingDatabaseLink:
            def __init__(self):
                self.statements = []

            def execute(self, statement, params):
                self.statements.append((str(statement), params))
                return self

            def first(self):
                return None

        connection = NoMatchingDatabaseLink()
        attachment = EquipmentCalibrationRetestWorkItem()
        set_committed_value(attachment, "status", "assigned")
        for field, value in {
            "original_test_record_id": 10, "report_action_id": 20,
            "assessment_id": 30, "report_id": 40,
        }.items():
            set_committed_value(attachment, field, value)
        attachment.status = "result_imported"
        attachment.retest_test_record_id = 11
        attachment.import_batch_id = 12
        with self.assertRaisesRegex(ValueError, "relationships do not match"):
            _guard_calibration_retest_work_item_update(None, connection, attachment)
        self.assertIn("laboratory_optocoupler_retests", connection.statements[0][0])
        self.assertIn("equipment_calibration_impact_report_actions", connection.statements[0][0])
        self.assertEqual(connection.statements[0][1]["original_id"], 10)

        connection = NoMatchingDatabaseLink()
        review = EquipmentCalibrationRetestWorkItem()
        set_committed_value(review, "status", "result_imported")
        set_committed_value(review, "created_by", 7)
        set_committed_value(review, "assigned_to", 8)
        set_committed_value(review, "retest_test_record_id", 11)
        review.status = "reviewed"
        review.reviewed_by = 9
        review.reviewed_at = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        review.review_notes = "Independent technical review"
        with self.assertRaisesRegex(ValueError, "passing result recorded by another person"):
            _guard_calibration_retest_work_item_update(None, connection, review)

        connection = NoMatchingDatabaseLink()
        closure = EquipmentCalibrationRetestWorkItem()
        set_committed_value(closure, "status", "reviewed")
        set_committed_value(closure, "created_by", 7)
        set_committed_value(closure, "assigned_to", 8)
        set_committed_value(closure, "reviewed_by", 9)
        set_committed_value(closure, "retest_test_record_id", 11)
        closure.status = "completed"
        closure.completed_by = 10
        from datetime import datetime, timezone
        closure.completed_at = datetime.now(timezone.utc)
        with self.assertRaisesRegex(ValueError, "passing result recorded by another person"):
            _guard_calibration_retest_work_item_update(None, connection, closure)


    def test_calibration_retest_work_item_insert_requires_matching_reviewed_sources(self):
        from types import SimpleNamespace
        from app.models.optocoupler import (
            EquipmentCalibrationRetestWorkItem,
            _validate_calibration_retest_work_item_insert,
        )

        class QueryResult:
            def __init__(self, row):
                self.row = row

            def first(self):
                return self.row

        class Connection:
            def __init__(self, row):
                self.row = row
                self.statement = ""

            def execute(self, statement, params):
                self.statement = str(statement)
                self.params = params
                return QueryResult(self.row)

        item = EquipmentCalibrationRetestWorkItem(
            report_action_id=20, assessment_id=30, report_id=40,
            original_test_record_id=10, assigned_to=8, created_by=7,
        )
        no_link = Connection(None)
        with self.assertRaisesRegex(ValueError, "reviewed assessment, planned retest action"):
            _validate_calibration_retest_work_item_insert(None, no_link, item)
        self.assertIn("equipment_calibrations", no_link.statement)
        self.assertIn("original.verdict = 'fail'", no_link.statement)

        mismatch = Connection({
            "equipment_id": 5,
            "candidate_test_record_ids": [99],
            "affected_report_ids": [40],
        })
        with self.assertRaisesRegex(ValueError, "listed in the reviewed assessment snapshots"):
            _validate_calibration_retest_work_item_insert(None, mismatch, item)

        valid = Connection({
            "equipment_id": 5,
            "candidate_test_record_ids": [10],
            "affected_report_ids": [40],
        })
        _validate_calibration_retest_work_item_insert(None, valid, item)
        self.assertEqual(valid.params["action_id"], 20)
        self.assertEqual(valid.params["assessment_id"], 30)


    def test_calibration_impact_assessment_insert_validates_snapshot_and_source(self):
        from app.models.core import (
            EquipmentCalibrationImpactAssessment,
            _validate_calibration_impact_assessment_insert,
        )

        class Result:
            def __init__(self, row):
                self.row = row

            def first(self):
                return self.row

        class Connection:
            def __init__(self, row):
                self.row = row

            def execute(self, statement, params):
                self.statement = str(statement)
                self.params = params
                return Result(self.row)

        item = EquipmentCalibrationImpactAssessment(
            equipment_id=7, calibration_id=8,
            candidate_test_record_ids=[10, 11],
            candidate_ic_electrical_measurement_ids=[],
            candidate_ic_package_inspection_ids=[],
            candidate_ic_reliability_study_ids=[],
            affected_ic_reliability_report_ids=[],
            candidate_usage_record_ids=[20], candidate_task_ids=[30],
            candidate_reliability_study_ids=[],
            affected_report_ids=[40], affected_reliability_report_ids=[],
            assessment_rationale="Assess impact of adverse calibration",
            evidence_reference="CAL-8", status="pending", created_by=9,
        )
        connection = Connection({"equipment_id": 7, "result": "fail"})
        _validate_calibration_impact_assessment_insert(None, connection, item)
        self.assertEqual(connection.params["calibration_id"], 8)

        item.candidate_test_record_ids = [10, 10]
        with self.assertRaisesRegex(ValueError, "unique list"):
            _validate_calibration_impact_assessment_insert(None, connection, item)
        item.candidate_test_record_ids = [10, 11]
        with self.assertRaisesRegex(ValueError, "adverse calibration"):
            _validate_calibration_impact_assessment_insert(
                None, Connection({"equipment_id": 99, "result": "pass"}), item,
            )

    def test_calibration_report_action_insert_requires_reviewed_snapshot(self):
        from app.models.core import (
            EquipmentCalibrationImpactReportAction,
            _validate_calibration_impact_report_action_insert,
        )

        class Result:
            def __init__(self, row):
                self.row = row

            def first(self):
                return self.row

        class Connection:
            def __init__(self, row):
                self.row = row

            def execute(self, statement, params):
                self.statement = str(statement)
                self.params = params
                return Result(self.row)

        item = EquipmentCalibrationImpactReportAction(
            assessment_id=7, report_id=8, action_type="revise",
            status="planned", rationale="Revise affected customer report",
            created_by=9,
        )
        valid = Connection({
            "status": "reviewed", "disposition": "report_revision",
            "affected_report_ids": [8, 10], "report_status": "approved",
        })
        _validate_calibration_impact_report_action_insert(None, valid, item)
        self.assertEqual(valid.params, {"assessment_id": 7, "report_id": 8})

        for row in (
            {"status": "pending", "disposition": "report_revision", "affected_report_ids": [8], "report_status": "approved"},
            {"status": "reviewed", "disposition": "report_withdrawal", "affected_report_ids": [8], "report_status": "approved"},
            {"status": "reviewed", "disposition": "report_revision", "affected_report_ids": [10], "report_status": "approved"},
            {"status": "reviewed", "disposition": "report_revision", "affected_report_ids": [8], "report_status": "draft"},
        ):
            with self.subTest(row=row):
                with self.assertRaisesRegex(ValueError, "reviewed disposition"):
                    _validate_calibration_impact_report_action_insert(None, Connection(row), item)


    def test_calibration_restriction_and_notice_history_are_controlled(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.core import (
            EquipmentCalibrationReportRestriction,
            EquipmentCalibrationReportRestrictionNotice,
            EquipmentCalibrationImpactNonconformity,
            _guard_calibration_report_restriction_update,
            _guard_calibration_restriction_notice_acknowledgement,
            _block_calibration_impact_link_mutation,
            _block_sample_workflow_delete,
        )
        from datetime import datetime, timezone
        restriction = EquipmentCalibrationReportRestriction()
        set_committed_value(restriction, "status", "pending")
        set_committed_value(restriction, "created_by", 7)
        restriction.status = "active"
        restriction.approved_by = 8
        restriction.approved_at = datetime.now(timezone.utc)
        restriction.approval_notes = "Independent approval"
        _guard_calibration_report_restriction_update(None, None, restriction)

        released = EquipmentCalibrationReportRestriction()
        set_committed_value(released, "status", "active")
        set_committed_value(released, "created_by", 7)
        set_committed_value(released, "approved_by", 8)
        released.status = "released"
        released.released_by = 9
        released.released_at = datetime.now(timezone.utc)
        released.release_reason = "Risk resolved"
        released.release_evidence = "Evidence reference"
        _guard_calibration_report_restriction_update(None, None, released)

        notice = EquipmentCalibrationReportRestrictionNotice()
        for field in ("acknowledged_at", "acknowledged_by_name", "acknowledgement_reference", "acknowledgement_recorded_by"):
            set_committed_value(notice, field, None)
        from datetime import datetime, timedelta, timezone
        set_committed_value(notice, "sent_at", datetime.now(timezone.utc) - timedelta(minutes=5))
        notice.acknowledged_at = datetime.now(timezone.utc)
        notice.acknowledged_by_name = "Customer QA"
        notice.acknowledgement_reference = "Email reply"
        notice.acknowledgement_recorded_by = 10
        _guard_calibration_restriction_notice_acknowledgement(None, None, notice)
        set_committed_value(notice, "acknowledged_at", notice.acknowledged_at)
        set_committed_value(notice, "acknowledged_by_name", notice.acknowledged_by_name)
        set_committed_value(notice, "acknowledgement_reference", notice.acknowledgement_reference)
        set_committed_value(notice, "acknowledgement_recorded_by", notice.acknowledgement_recorded_by)

        notice.acknowledgement_reference = "overwritten"
        with self.assertRaisesRegex(ValueError, "cannot be overwritten"):
            _guard_calibration_restriction_notice_acknowledgement(None, None, notice)

        link = EquipmentCalibrationImpactNonconformity()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_calibration_impact_link_mutation(None, None, link)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_sample_workflow_delete(None, None, link)


class CalibrationRestrictionNoticeUniquenessTests(unittest.TestCase):
    def test_one_notice_per_restriction_and_original_delivery_is_database_enforced(self):
        from app.models.core import EquipmentCalibrationReportRestrictionNotice

        unique_constraints = {
            tuple(column.name for column in constraint.columns)
            for constraint in EquipmentCalibrationReportRestrictionNotice.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("restriction_id", "original_delivery_id"), unique_constraints)


if __name__ == "__main__":
    unittest.main()

class AdditionalQualityHistoryProtectionTests(unittest.TestCase):
    def test_environmental_condition_readings_are_append_only(self):
        item = EnvironmentalConditionReading()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_environment_reading_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_environment_reading_delete(None, None, item)

    def test_management_review_action_events_are_append_only(self):
        item = ManagementReviewActionEvent()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_management_review_action_event_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_management_review_action_event_delete(None, None, item)

    def test_audit_finding_nonconformity_links_are_append_only(self):
        item = AuditFindingNonconformityLink()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_audit_finding_link_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_audit_finding_link_delete(None, None, item)

    def test_quality_history_source_foreign_keys_restrict_deletion(self):
        checks = (
            (EnvironmentalConditionReading, "limit_id"),
            (ManagementReviewActionEvent, "action_id"),
            (AuditFindingNonconformityLink, "audit_id"),
            (AuditFindingNonconformityLink, "nonconformity_id"),
        )
        for model, column_name in checks:
            with self.subTest(model=model.__name__, column=column_name):
                foreign_key = next(
                    fk for fk in model.__table__.foreign_keys
                    if fk.parent.name == column_name
                )
                self.assertEqual(foreign_key.ondelete, "RESTRICT")

class DocumentReadHistoryProtectionTests(unittest.TestCase):
    def test_document_read_events_are_append_only(self):
        from app.models.document_read_assignments import (
            DocumentReadAssignmentEvent,
            _block_document_read_event_mutation,
            _block_document_read_event_delete,
        )
        item = DocumentReadAssignmentEvent()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_document_read_event_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_document_read_event_delete(None, None, item)

    def test_document_read_event_parent_and_actor_are_restricted(self):
        from app.models.document_read_assignments import DocumentReadAssignmentEvent
        checks = (
            (DocumentReadAssignmentEvent, "assignment_id"),
            (DocumentReadAssignmentEvent, "actor_id"),
        )
        for model, column_name in checks:
            foreign_key = next(fk for fk in model.__table__.foreign_keys if fk.parent.name == column_name)
            self.assertEqual(foreign_key.ondelete, "RESTRICT")


class LaboratoryComplaintStatusModelGuardTests(unittest.TestCase):
    def _transition(self, previous, current, **fields):
        from app.models.laboratory_complaints import LaboratoryComplaint
        from datetime import datetime, timezone
        item = LaboratoryComplaint(created_by=1, status=previous)
        set_committed_value(item, "created_by", 1)
        baseline = {
            "assigned_to": 2 if previous in {"investigating", "response_review", "response_approved", "response_sent", "closed"} else None,
            "investigation_summary": "Prior investigation" if previous in {"response_review", "response_approved", "response_sent", "closed"} else None,
            "root_cause": "Prior root cause" if previous in {"response_review", "response_approved", "response_sent", "closed"} else None,
            "corrective_action": "Prior corrective action" if previous in {"response_review", "response_approved", "response_sent", "closed"} else None,
            "proposed_response": "Prior response" if previous in {"response_review", "response_approved", "response_sent", "closed"} else None,
            "response_reviewed_by": 3 if previous in {"response_approved", "response_sent", "closed"} else None,
            "response_reviewed_at": datetime(2026, 12, 1, tzinfo=timezone.utc) if previous in {"response_approved", "response_sent", "closed"} else None,
            "response_review_notes": "Prior review" if previous in {"response_approved", "response_sent", "closed"} else None,
            "response_sent_by": 4 if previous in {"response_sent", "closed"} else None,
            "response_sent_at": datetime(2026, 12, 2, tzinfo=timezone.utc) if previous in {"response_sent", "closed"} else None,
            "response_delivery_method": "email" if previous in {"response_sent", "closed"} else None,
            "response_evidence_reference": "MAIL-TRACE-OLD" if previous in {"response_sent", "closed"} else None,
            "closure_notes": "Prior closure" if previous == "closed" else None,
            "closed_by": 5 if previous == "closed" else None,
            "closed_at": datetime.now(timezone.utc) if previous == "closed" else None,
        }
        set_committed_value(item, "status", previous)
        for name, value in baseline.items():
            set_committed_value(item, name, value)
        item.status = current
        if previous == "closed" and current == "received":
            for name in baseline:
                setattr(item, name, None)
        for name, value in fields.items():
            setattr(item, name, value)
        return item

    def test_complaint_state_machine_accepts_complete_controlled_transitions(self):
        from datetime import datetime, timezone
        from app.models.laboratory_complaints import _guard_laboratory_complaint_status_transition

        cases = (
            self._transition("received", "investigating", assigned_to=2),
            self._transition(
                "investigating", "response_review", assigned_to=2,
                investigation_summary="Investigation completed",
                root_cause="Verified root cause", corrective_action="Corrective action defined",
                proposed_response="Customer response prepared",
            ),
            self._transition(
                "response_review", "response_approved", assigned_to=2,
                response_reviewed_by=3, response_reviewed_at=datetime.now(timezone.utc),
                response_review_notes="Independently reviewed and approved",
            ),
            self._transition(
                "response_review", "investigating", assigned_to=2,
                response_reviewed_by=3, response_reviewed_at=datetime.now(timezone.utc),
                response_review_notes="Response rejected; revise the investigation",
            ),
            self._transition(
                "response_approved", "response_sent",
                response_sent_by=4, response_sent_at=datetime.now(timezone.utc),
                response_delivery_method="email", response_evidence_reference="MAIL-TRACE-001",
            ),
            self._transition(
                "response_sent", "closed", assigned_to=2, response_reviewed_by=3,
                response_sent_by=4, closed_by=5, closed_at=datetime.now(timezone.utc),
                closure_notes="Customer response delivered and quality review completed",
            ),
            self._transition("closed", "received"),
        )
        for item in cases:
            with self.subTest(previous=inspect(item).attrs.status.history.deleted,
                              current=item.status):
                _guard_laboratory_complaint_status_transition(None, None, item)

    def test_complaint_fields_cannot_change_without_a_status_transition(self):
        from app.models.laboratory_complaints import (
            LaboratoryComplaint, _guard_laboratory_complaint_status_transition,
        )
        item = LaboratoryComplaint(created_by=1, status="received", subject="Original subject")
        set_committed_value(item, "created_by", 1)
        set_committed_value(item, "status", "received")
        set_committed_value(item, "subject", "Original subject")
        item.subject = "Unreviewed direct edit"
        with self.assertRaisesRegex(ValueError, "controlled status transition"):
            _guard_laboratory_complaint_status_transition(None, None, item)


    def test_complaint_state_machine_rejects_bypassed_or_incomplete_transitions(self):
        from datetime import datetime
        from app.models.laboratory_complaints import _guard_laboratory_complaint_status_transition

        from datetime import timedelta, timezone
        invalid = (
            self._transition("received", "closed", closed_by=9, closed_at=datetime.now(),
                             closure_notes="Attempted direct closure"),
            self._transition("response_sent", "closed", assigned_to=2,
                             response_reviewed_by=3, response_sent_by=4, closed_by=5,
                             closed_at=datetime.now(timezone.utc) + timedelta(days=1),
                             closure_notes="Future-dated complaint closure"),
            self._transition("received", "investigating", assigned_to=1),
            self._transition("investigating", "response_review", assigned_to=2),
            self._transition("response_review", "response_approved", assigned_to=2,
                             response_reviewed_by=2, response_reviewed_at=datetime.now(),
                             response_review_notes="Self-reviewed"),
            self._transition("response_approved", "response_sent"),
            self._transition("response_sent", "closed", assigned_to=2,
                             response_reviewed_by=3, response_sent_by=4,
                             closed_by=4, closed_at=datetime.now(),
                             closure_notes="Same sender closed complaint"),
            self._transition("closed", "received", assigned_to=2),
            self._transition("received", "investigating", assigned_to=2, subject="Tampered complaint subject"),
        )
        for item in invalid:
            with self.subTest(current=item.status):
                with self.assertRaises(ValueError):
                    _guard_laboratory_complaint_status_transition(None, None, item)


class LaboratoryComplaintEventModelGuardTests(unittest.TestCase):
    def test_complaint_event_insert_requires_valid_state_transition_and_order(self):
        from datetime import datetime, timedelta, timezone
        from app.models.laboratory_complaints import (
            LaboratoryComplaintEvent, _validate_complaint_event_insert,
        )

        now = datetime.now(timezone.utc)

        class Result:
            def __init__(self, rows):
                self.rows = rows
            def mappings(self):
                return self
            def all(self):
                return self.rows

        class Connection:
            def __init__(self, rows):
                self.rows = rows
            def execute(self, statement, params):
                return Result(self.rows)

        def make(action, source, target, at):
            return LaboratoryComplaintEvent(
                complaint_id=7, action=action, from_status=source,
                to_status=target, notes="Traceable complaint workflow event",
                actor_user_id=9, occurred_at=at,
            )

        _validate_complaint_event_insert(
            None, Connection([]), make("received", "", "received", now),
        )
        without_timestamp = LaboratoryComplaintEvent(
            complaint_id=7, action="received", from_status="",
            to_status="received", notes="Complaint registered and logged",
            actor_user_id=9,
        )
        _validate_complaint_event_insert(None, Connection([]), without_timestamp)
        self.assertIsNotNone(without_timestamp.occurred_at)
        self.assertIsNotNone(without_timestamp.occurred_at.tzinfo)
        history = [{"action": "received", "to_status": "received", "occurred_at": now - timedelta(minutes=2)}]
        _validate_complaint_event_insert(
            None, Connection(history),
            make("assigned", "received", "investigating", now - timedelta(minutes=1)),
        )
        _validate_complaint_event_insert(
            None, Connection([{
                "action": "assigned", "to_status": "investigating",
                "occurred_at": now - timedelta(minutes=2),
            }]),
            make("nonconformity_linked", "investigating", "investigating",
                 now - timedelta(minutes=1)),
        )

        recent_history = [{
            "action": "received", "to_status": "received",
            "occurred_at": now - timedelta(minutes=1),
        }]
        invalid = (
            ([], make("assigned", "received", "investigating", now)),
            ([], make("received", "", "received", now + timedelta(days=1))),
            (history, make("received", "", "received", now + timedelta(minutes=1))),
            (history, make("assigned", "investigating", "response_review", now - timedelta(minutes=1))),
            (recent_history, make("assigned", "received", "investigating", now - timedelta(minutes=2))),
            (history, make("unknown", "received", "closed", now - timedelta(minutes=1))),
        )
        for rows, item in invalid:
            with self.subTest(action=item.action, source=item.from_status):
                with self.assertRaises(ValueError):
                    _validate_complaint_event_insert(None, Connection(rows), item)

        naive = make("received", "", "received", now.replace(tzinfo=None))
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            _validate_complaint_event_insert(None, Connection([]), naive)


class ComplaintNonconformityLinkInsertGuardTests(unittest.TestCase):
    def test_complaint_ncr_link_requires_matching_open_complaint_and_sample(self):
        from datetime import datetime, timedelta, timezone
        from app.models.laboratory_complaints import (
            LaboratoryComplaintNonconformity,
            _validate_complaint_nonconformity_link_insert,
        )

        class Result:
            def __init__(self, row):
                self.row = row
            def mappings(self):
                return self
            def first(self):
                return self.row

        class Connection:
            def __init__(self, row):
                self.row = row
            def execute(self, statement, params):
                return Result(self.row)

        row = {
            "complaint_status": "investigating",
            "complaint_sample_id": 33,
            "nonconformity_sample_id": 33,
        }
        def link(**changes):
            values = dict(
                complaint_id=1, nonconformity_id=2,
                linkage_reason="Linked sample investigation and corrective work",
                linked_by=7, linked_at=datetime.now(timezone.utc),
            )
            values.update(changes)
            return LaboratoryComplaintNonconformity(**values)

        _validate_complaint_nonconformity_link_insert(None, Connection(row), link())
        no_timestamp = link(linked_at=None)
        _validate_complaint_nonconformity_link_insert(None, Connection(row), no_timestamp)
        self.assertIsNotNone(no_timestamp.linked_at.tzinfo)

        invalid = (
            (row, {"complaint_id": True}),
            (row, {"linked_by": False}),
            (row, {"linkage_reason": "  "}),
            (None, {}),
            ({**row, "complaint_status": "closed"}, {}),
            ({**row, "nonconformity_sample_id": 99}, {}),
            (row, {"linked_at": datetime.now()}),
            (row, {"linked_at": datetime.now(timezone.utc) + timedelta(days=1)}),
        )
        for result_row, changes in invalid:
            with self.subTest(changes=changes, result_row=result_row):
                with self.assertRaises(ValueError):
                    _validate_complaint_nonconformity_link_insert(
                        None, Connection(result_row), link(**changes),
                    )


class NonconformityLifecycleModelGuardTests(unittest.TestCase):
    def _item(self, status="open"):
        from datetime import datetime, timezone
        from app.models.quality import Nonconformity
        values = {
            "id": 501, "nc_code": "NC-MODEL-501",
            "title": "Optocoupler CTR deviation", "description": "Measured CTR below acceptance limit",
            "source": "laboratory_optocoupler", "task_id": 11, "sample_id": 22,
            "report_id": 33, "optocoupler_test_record_id": None,
            "laboratory_optocoupler_test_record_id": 44,
            "reliability_observation_id": None,
            "laboratory_reliability_observation_id": None,
            "electrical_measurement_id": None,
            "immediate_action": "Affected sample held", "root_cause": "Fixture drift",
            "corrective_action": "Replace fixture", "effectiveness_check": None,
            "due_at": datetime(2026, 12, 20, tzinfo=timezone.utc),
            "risk_level": "high", "risk_assessment": "Potential impact to released results",
            "effectiveness_verified_by": None, "effectiveness_verified_at": None,
            "effectiveness_outcome": None, "effectiveness_evidence_reference": None,
            "status": status, "owner_id": 20, "created_by": 10,
            "closed_by": None, "created_at": datetime(2026, 12, 1, tzinfo=timezone.utc),
            "closed_at": None,
        }
        item = Nonconformity(**values)
        for name, value in values.items():
            set_committed_value(item, name, value)
        return item

    def test_new_nonconformity_must_start_open_without_closure_or_verification(self):
        from datetime import datetime, timezone
        from app.models.quality import Nonconformity, _validate_nonconformity_insert
        values = dict(
            nc_code="NC-NEW-501", title="Optocoupler CTR deviation",
            description="Measured CTR below the approved acceptance limit",
            source="laboratory_optocoupler", task_id=11, sample_id=22,
            report_id=33, laboratory_optocoupler_test_record_id=44,
            immediate_action="Affected sample held", due_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            risk_level="high", risk_assessment="Potential impact to released customer results",
            status="open", owner_id=20, created_by=10,
        )
        item = Nonconformity(**values)
        _validate_nonconformity_insert(None, None, item)
        self.assertEqual(item.status, "open")
        self.assertIsNotNone(item.created_at.tzinfo)

        invalid = (
            {"status": "closed"},
            {"created_by": True},
            {"owner_id": False},
            {"sample_id": True},
            {"due_at": datetime(2026, 12, 20)},
            {"risk_level": "critical", "risk_assessment": None},
            {"effectiveness_outcome": "passed"},
            {"closed_by": 40},
        )
        for changes in invalid:
            candidate = Nonconformity(**{**values, **changes})
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    _validate_nonconformity_insert(None, None, candidate)


    def test_nonconformity_allows_controlled_investigation_and_passed_verification(self):
        from datetime import datetime, timezone
        from app.models.quality import _guard_nonconformity_update

        investigating = self._item("open")
        investigating.status = "investigating"
        investigating.immediate_action = "Lot held and customer impact review initiated"
        _guard_nonconformity_update(None, None, investigating)

        verified = self._item("action_pending")
        verified.status = "effectiveness_check"
        verified.effectiveness_check = "Independent repeat test confirmed corrective action effectiveness"
        verified.effectiveness_verified_by = 30
        verified.effectiveness_verified_at = datetime.now(timezone.utc)
        verified.effectiveness_outcome = "passed"
        verified.effectiveness_evidence_reference = "EV-NC-501-PASS"
        _guard_nonconformity_update(None, None, verified)

    def test_nonconformity_allows_failed_verification_and_reopen_reset(self):
        from datetime import datetime, timezone
        from app.models.quality import _guard_nonconformity_update

        failed = self._item("action_pending")
        failed.effectiveness_check = "Independent follow-up test did not meet the acceptance criteria"
        failed.effectiveness_verified_by = 30
        failed.effectiveness_verified_at = datetime.now(timezone.utc)
        failed.effectiveness_outcome = "failed"
        failed.effectiveness_evidence_reference = "EV-NC-501-FAIL"
        _guard_nonconformity_update(None, None, failed)

        reopened = self._item("closed")
        set_committed_value(reopened, "effectiveness_check", "Previous verification passed")
        set_committed_value(reopened, "effectiveness_verified_by", 30)
        set_committed_value(reopened, "effectiveness_verified_at", datetime.now(timezone.utc))
        set_committed_value(reopened, "effectiveness_outcome", "passed")
        set_committed_value(reopened, "effectiveness_evidence_reference", "EV-NC-501-PASS")
        set_committed_value(reopened, "closed_by", 40)
        set_committed_value(reopened, "closed_at", datetime.now(timezone.utc))
        reopened.status = "action_pending"
        reopened.closed_by = None
        reopened.closed_at = None
        reopened.effectiveness_check = None
        reopened.effectiveness_verified_by = None
        reopened.effectiveness_verified_at = None
        reopened.effectiveness_outcome = None
        reopened.effectiveness_evidence_reference = None
        _guard_nonconformity_update(None, None, reopened)

    def test_nonconformity_rejects_direct_closure_self_verification_and_identity_edits(self):
        from datetime import datetime, timezone
        from app.models.quality import _guard_nonconformity_update

        direct_close = self._item("open")
        direct_close.status = "closed"
        direct_close.closed_by = 40
        direct_close.closed_at = datetime.now(timezone.utc)
        with self.assertRaises(ValueError):
            _guard_nonconformity_update(None, None, direct_close)

        self_verification = self._item("action_pending")
        self_verification.status = "effectiveness_check"
        self_verification.effectiveness_check = "Verification notes"
        self_verification.effectiveness_verified_by = 10
        self_verification.effectiveness_verified_at = datetime.now(timezone.utc)
        self_verification.effectiveness_outcome = "passed"
        self_verification.effectiveness_evidence_reference = "EV-501"
        with self.assertRaises(ValueError):
            _guard_nonconformity_update(None, None, self_verification)

        identity_edit = self._item("open")
        identity_edit.sample_id = 999
        with self.assertRaisesRegex(ValueError, "identity and ownership"):
            _guard_nonconformity_update(None, None, identity_edit)

    def test_nonconformity_requires_reopen_before_corrective_action_changes_after_verification(self):
        from datetime import datetime, timezone
        from app.models.quality import _guard_nonconformity_update
        item = self._item("effectiveness_check")
        set_committed_value(item, "effectiveness_verified_at", datetime.now(timezone.utc))
        set_committed_value(item, "effectiveness_outcome", "passed")
        item.corrective_action = "Changed after verification"
        with self.assertRaisesRegex(ValueError, "cannot change after effectiveness verification"):
            _guard_nonconformity_update(None, None, item)

    def test_nonconformity_closure_requires_verified_independent_actor_and_chronology(self):
        from datetime import datetime, timedelta, timezone
        from app.models.quality import _guard_nonconformity_update
        item = self._item("effectiveness_check")
        verified_at = datetime.now(timezone.utc)
        set_committed_value(item, "effectiveness_check", "Independent repeat testing passed")
        set_committed_value(item, "effectiveness_verified_by", 30)
        set_committed_value(item, "effectiveness_verified_at", verified_at)
        set_committed_value(item, "effectiveness_outcome", "passed")
        set_committed_value(item, "effectiveness_evidence_reference", "EV-NC-501")
        item.status = "closed"
        item.closed_by = 40
        item.closed_at = verified_at + timedelta(minutes=1)
        _guard_nonconformity_update(None, None, item)

        early = self._item("effectiveness_check")
        set_committed_value(early, "effectiveness_check", "Independent repeat testing passed")
        set_committed_value(early, "effectiveness_verified_by", 30)
        set_committed_value(early, "effectiveness_verified_at", verified_at)
        set_committed_value(early, "effectiveness_outcome", "passed")
        set_committed_value(early, "effectiveness_evidence_reference", "EV-NC-501")
        early.status = "closed"
        early.closed_by = 40
        early.closed_at = verified_at - timedelta(minutes=1)
        with self.assertRaises(ValueError):
            _guard_nonconformity_update(None, None, early)


    def test_nonconformity_rejects_unverified_effectiveness_field_edits(self):
        from app.models.quality import _guard_nonconformity_update
        item = self._item("action_pending")
        item.effectiveness_outcome = "passed"
        with self.assertRaisesRegex(ValueError, "controlled lifecycle"):
            _guard_nonconformity_update(None, None, item)

    def test_calibration_retest_nc_model_closure_requires_verified_capa_chain(self):
        from datetime import datetime, timezone
        from app.models.quality import _validate_calibration_retest_capa_closure

        class Result:
            def __init__(self, rows):
                self.rows = rows
            def mappings(self):
                return self
            def all(self):
                return self.rows

        class Connection:
            def __init__(self, rows):
                self.rows = rows
            def execute(self, statement, params):
                self.asserted_sql = str(statement).lower()
                self.asserted_params = params
                return Result(self.rows)

        now = datetime.now(timezone.utc)
        def action(action_id, status="verified", supersedes=None, outcome="effective"):
            return {
                "id": action_id, "status": status,
                "supersedes_action_id": supersedes,
                "verification_outcome": outcome,
                "verification_evidence": "Independent repeat test evidence",
                "verification_notes": "Effectiveness confirmed against acceptance criteria",
                "verified_by": 90, "verified_at": now,
                "proposed_by": 70, "owner_id": 80, "implemented_by": 85,
            }

        closed_at = now
        valid = Connection([action(1)])
        _validate_calibration_retest_capa_closure(valid, 501, closed_at)
        self.assertEqual(valid.asserted_params, {"nonconformity_id": 501})
        self.assertIn("for update", valid.asserted_sql)
        with self.assertRaisesRegex(ValueError, "at least one CAPA"):
            _validate_calibration_retest_capa_closure(Connection([]), 501, closed_at)
        with self.assertRaisesRegex(ValueError, "Every calibration retest CAPA"):
            _validate_calibration_retest_capa_closure(Connection([action(1, "implemented")]), 501, closed_at)
        with self.assertRaisesRegex(ValueError, "(?i)ineffective capa actions require"):
            _validate_calibration_retest_capa_closure(Connection([action(1, "ineffective", outcome="ineffective")]), 501, closed_at)

        chain = [
            action(1, "ineffective", outcome="ineffective"),
            action(2, "verified", supersedes=1),
        ]
        _validate_calibration_retest_capa_closure(Connection(chain), 501, closed_at)
        bad_chain = [
            action(1, "ineffective", outcome="ineffective"),
            action(2, "verified", supersedes=99),
        ]
        with self.assertRaisesRegex(ValueError, "supersede an ineffective action"):
            _validate_calibration_retest_capa_closure(Connection(bad_chain), 501, closed_at)
        ineffective_without_evidence = action(4, "ineffective", outcome="ineffective")
        ineffective_without_evidence["verification_evidence"] = " "
        with self.assertRaisesRegex(ValueError, "complete independent effectiveness"):
            _validate_calibration_retest_capa_closure(
                Connection([ineffective_without_evidence, action(5, supersedes=4)]),
                501, closed_at,
            )
        ineffective_with_wrong_outcome = action(6, "ineffective", outcome="effective")
        with self.assertRaisesRegex(ValueError, "complete independent effectiveness"):
            _validate_calibration_retest_capa_closure(
                Connection([ineffective_with_wrong_outcome, action(7, supersedes=6)]),
                501, closed_at,
            )
        future_verification = action(3)
        future_verification["verified_at"] = closed_at.replace(year=closed_at.year + 1)
        with self.assertRaisesRegex(ValueError, "complete independent effectiveness"):
            _validate_calibration_retest_capa_closure(Connection([future_verification]), 501, closed_at)

    def test_calibration_retest_nc_status_update_invokes_capa_closure_guard(self):
        from datetime import datetime, timedelta, timezone
        from app.models.quality import _guard_nonconformity_update

        class Result:
            def mappings(self):
                return self
            def all(self):
                return [{
                    "id": 1, "status": "verified", "supersedes_action_id": None,
                    "verification_outcome": "effective",
                    "verification_evidence": "Independent repeat test evidence",
                    "verification_notes": "Effectiveness confirmed against criteria",
                    "verified_by": 90, "verified_at": verified_at,
                    "proposed_by": 70, "owner_id": 80, "implemented_by": 85,
                }]

        class Connection:
            def execute(self, statement, params):
                self.params = params
                return Result()

        verified_at = datetime.now(timezone.utc)
        item = self._item("effectiveness_check")
        set_committed_value(item, "source", "calibration_retest")
        set_committed_value(item, "effectiveness_check", "Independent retest confirms effectiveness")
        set_committed_value(item, "effectiveness_verified_by", 30)
        set_committed_value(item, "effectiveness_verified_at", verified_at)
        set_committed_value(item, "effectiveness_outcome", "passed")
        set_committed_value(item, "effectiveness_evidence_reference", "EV-RETEST-501")
        item.status = "closed"
        item.closed_by = 40
        item.closed_at = verified_at + timedelta(minutes=1)
        connection = Connection()
        _guard_nonconformity_update(None, connection, item)
        self.assertEqual(connection.params, {"nonconformity_id": 501})

        missing_capa = self._item("effectiveness_check")
        set_committed_value(missing_capa, "source", "calibration_retest")
        set_committed_value(missing_capa, "effectiveness_check", "Independent retest confirms effectiveness")
        set_committed_value(missing_capa, "effectiveness_verified_by", 30)
        set_committed_value(missing_capa, "effectiveness_verified_at", verified_at)
        set_committed_value(missing_capa, "effectiveness_outcome", "passed")
        set_committed_value(missing_capa, "effectiveness_evidence_reference", "EV-RETEST-501")
        missing_capa.status = "closed"
        missing_capa.closed_by = 40
        missing_capa.closed_at = verified_at + timedelta(minutes=1)

        class EmptyResult:
            def mappings(self):
                return self
            def all(self):
                return []
        class EmptyConnection:
            def execute(self, statement, params):
                return EmptyResult()
        with self.assertRaisesRegex(ValueError, "at least one CAPA"):
            _guard_nonconformity_update(None, EmptyConnection(), missing_capa)


    def test_nonconformity_records_cannot_be_deleted(self):
        from app.models.quality import _block_nonconformity_delete
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_nonconformity_delete(None, None, self._item())


class ComplaintLinkHistoryProtectionTests(unittest.TestCase):
    def test_complaint_nonconformity_links_are_append_only(self):
        from app.models.laboratory_complaints import (
            LaboratoryComplaintNonconformity,
            _block_complaint_nonconformity_link_mutation,
            _block_complaint_nonconformity_link_delete,
        )
        item = LaboratoryComplaintNonconformity()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_complaint_nonconformity_link_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_complaint_nonconformity_link_delete(None, None, item)

    def test_complaint_nonconformity_link_constraints_preserve_both_parents_and_uniqueness(self):
        from app.models.laboratory_complaints import LaboratoryComplaintNonconformity
        model = LaboratoryComplaintNonconformity
        for column_name in ("complaint_id", "nonconformity_id"):
            with self.subTest(column=column_name):
                foreign_key = next(
                    fk for fk in model.__table__.foreign_keys
                    if fk.parent.name == column_name
                )
                self.assertEqual(foreign_key.ondelete, "RESTRICT")
        unique_constraints = {
            tuple(column.name for column in constraint.columns)
            for constraint in model.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("complaint_id", "nonconformity_id"), unique_constraints)

    def test_complaint_event_actor_and_parent_references_are_restricted(self):
        from app.models.laboratory_complaints import LaboratoryComplaintEvent
        checks = (("complaint_id", "RESTRICT"), ("actor_user_id", "RESTRICT"))
        for column_name, expected in checks:
            with self.subTest(column=column_name):
                foreign_key = next(
                    fk for fk in LaboratoryComplaintEvent.__table__.foreign_keys
                    if fk.parent.name == column_name
                )
                self.assertEqual(foreign_key.ondelete, expected)

class PersonnelCompetenceEvidenceProtectionTests(unittest.TestCase):
    def test_competence_assessments_are_append_only(self):
        from app.models.personnel import (
            PersonnelCompetenceAssessment,
            _block_competence_assessment_mutation,
            _block_competence_assessment_delete,
        )
        item = PersonnelCompetenceAssessment()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_competence_assessment_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_competence_assessment_delete(None, None, item)

    def test_competence_assessment_person_and_assessor_are_restricted(self):
        from app.models.personnel import PersonnelCompetenceAssessment
        for column_name in ("user_id", "assessor_id"):
            foreign_key = next(
                fk for fk in PersonnelCompetenceAssessment.__table__.foreign_keys
                if fk.parent.name == column_name
            )
            self.assertEqual(foreign_key.ondelete, "RESTRICT")

    def test_laboratory_reliability_events_are_append_only_and_restrict_history_parents(self):
        from app.models.laboratory_reliability import (
            LaboratoryReliabilityEvent,
            _block_reliability_event_mutation,
            _block_reliability_event_delete,
        )

        item = LaboratoryReliabilityEvent()
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_reliability_event_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_reliability_event_delete(None, None, item)

        expected = {"study_id": "RESTRICT", "actor_user_id": "RESTRICT"}
        for column_name, ondelete in expected.items():
            foreign_key = next(
                fk for fk in LaboratoryReliabilityEvent.__table__.foreign_keys
                if fk.parent.name == column_name
            )
            self.assertEqual(foreign_key.ondelete, ondelete)

