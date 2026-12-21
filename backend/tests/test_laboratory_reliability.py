import unittest
import pytest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy import event, inspect
from sqlalchemy.orm.attributes import set_committed_value

from app.models.laboratory_reliability import (
    LaboratoryReliabilityStudy,
    LaboratoryReliabilityEvent,
    LaboratoryReliabilityObservation,
    _block_reliability_observation_mutation,
    _block_reliability_observation_delete,
    LaboratoryReliabilityReport,
    LaboratoryReliabilityReportArtifact,
    LaboratoryReliabilityReportDelivery,
    LaboratoryReliabilityReportNotice,
    _block_reliability_artifact_delete,
    _block_reliability_artifact_mutation,
    _block_reliability_delivery_delete,
    _block_reliability_delivery_mutation,
    _block_reliability_report_delete,
    _guard_reliability_report_snapshot_update,
    _guard_reliability_notice_update,
    _block_reliability_notice_delete,
)

from app.api.quality import _validate_optocoupler_nc_transition, _validate_reliability_correction_nc_closure
from app.api.laboratory_reliability import (
    IMPORT_FIELDS,
    ReliabilityStudyCreate,
    _validate_reliability_specimen_quantity,
    _validate_reliability_completion_observations,
    _validate_reliability_sample_allocation,
    _validate_reliability_equipment_readiness,
    _as_utc,
    _validate_reliability_aliquot_allocation,
    _validate_reliability_unaliquoted_allocation,
    _validate_reliability_retention_conflict,
    ReliabilityInterruptionRequest,
    _finite_tree,
    _parse_reliability_rows,
    ReliabilityReportDecision,
    ReliabilityReportRevisionRequest,
    _build_reliability_report_pdf,
    _validate_reliability_report_snapshot,
    _validate_reliability_revision_link,
    _verify_reliability_delivery_artifact,
    _validate_reliability_replacement_delivery,
    _validate_reliability_notice_linkage,
    _reliability_notice_audit_details,
    _build_reliability_revision_content,
    _apply_approved_reliability_corrections,
    _reliability_correction_approval_audit_details,
    _reliability_attachment_content_disposition,
    _reliability_correction_review_audit_details,
    _reliability_correction_impact_audit_details,
    _reliability_correction_request_audit_details,
    _validate_reliability_correction_source_snapshot,
    _validate_reliability_correction_nonconformity_link,
    _reliability_report_revision_audit_details,
    ReliabilityObservationCorrectionCreate,
    ReliabilityReportDeliveryCreate,
    ReliabilityReportNoticeNotification,
    ReliabilityReportNoticeAcknowledgement,
    _initial_correction_impact_status,
    _validate_correction_impact_decision,
    ReliabilityCorrectionImpactAssessment,
    _locked_reliability_study_for_sample_query,
    _locked_reliability_report_query,
    _locked_reliability_report_series_query,
    _locked_reliability_notice_reports_query,
    _locked_reliability_specification_query,
    _locked_reliability_method_query,
    _locked_reliability_equipment_query,
    _lock_reliability_correction_source,
    _validate_no_pending_sample_custody_transfer,
    _validate_no_open_ordinary_test_tasks,
    _ensure_no_open_sample_disposition,
    _match_planned_reliability_timepoint,
    _validate_reliability_import_preview_integrity,
    _reliability_import_commit_audit_details,
    _reliability_import_source_download_audit_details,
    _normalize_and_validate_reliability_import_rows,
    _validate_reliability_failure_nc_coverage,
    _validate_reliability_nonconformity_sample_link,
    _validate_reliability_calibration_impact_scope,
)


class ReliabilityCalibrationImpactScopeTests(unittest.TestCase):
    def test_pending_assessment_blocks_linked_study(self):
        assessment = SimpleNamespace(
            id=41, calibration_id=9, candidate_reliability_study_ids=[7],
            affected_reliability_report_ids=[], status="pending", disposition=None,
            reviewed_by=None, reviewed_at=None, evidence_reference="calibration certificate review",
        )
        with self.assertRaises(HTTPException) as raised:
            _validate_reliability_calibration_impact_scope(
                study_id=7, report_id=None, assessments=[assessment],
            )
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("41", raised.exception.detail)

    def test_reviewed_no_impact_assessment_allows_linked_study_and_snapshots_evidence(self):
        assessment = SimpleNamespace(
            id=42, calibration_id=10, candidate_reliability_study_ids=[8],
            affected_reliability_report_ids=[], status="reviewed", disposition="no_impact",
            reviewed_by=5, reviewed_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
            evidence_reference="independent review record",
        )
        evidence = _validate_reliability_calibration_impact_scope(
            study_id=8, report_id=None, assessments=[assessment],
        )
        self.assertEqual(evidence[0]["assessment_id"], 42)
        self.assertEqual(evidence[0]["disposition"], "no_impact")
        self.assertEqual(evidence[0]["reviewed_by"], 5)

    def test_retest_or_report_restriction_disposition_blocks_until_released(self):
        for disposition in ("retest_required", "report_restriction", "report_revision", "report_withdrawal"):
            assessment = SimpleNamespace(
                id=43, calibration_id=11, candidate_reliability_study_ids=[],
                affected_reliability_report_ids=[99], status="reviewed", disposition=disposition,
                reviewed_by=6, reviewed_at=datetime.now(timezone.utc), evidence_reference="reviewed",
            )
            with self.subTest(disposition=disposition):
                with self.assertRaises(HTTPException) as raised:
                    _validate_reliability_calibration_impact_scope(
                        study_id=8, report_id=99, assessments=[assessment],
                    )
                self.assertEqual(raised.exception.status_code, 409)

    def test_unrelated_study_and_report_are_not_blocked(self):
        assessment = SimpleNamespace(
            id=44, calibration_id=12, candidate_reliability_study_ids=[70],
            affected_reliability_report_ids=[700], status="pending", disposition=None,
            reviewed_by=None, reviewed_at=None, evidence_reference="pending review",
        )
        self.assertEqual(
            _validate_reliability_calibration_impact_scope(
                study_id=8, report_id=99, assessments=[assessment],
            ),
            [],
        )


class ReliabilityEquipmentReadinessBoundaryTests(unittest.TestCase):
    def test_calibration_expiry_at_current_instant_is_rejected(self):
        now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
        with self.assertRaises(HTTPException) as context:
            _validate_reliability_equipment_readiness(
                status="available", calibration_due_at=now,
                maintenance_due_at=None, now=now,
            )
        self.assertEqual(context.exception.status_code, 409)

    def test_maintenance_expiry_at_current_instant_is_rejected(self):
        now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
        with self.assertRaises(HTTPException) as context:
            _validate_reliability_equipment_readiness(
                status="available", calibration_due_at=now.replace(day=8),
                maintenance_due_at=now, now=now,
            )
        self.assertEqual(context.exception.status_code, 409)

    def test_future_calibration_and_maintenance_dates_are_accepted(self):
        now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
        _validate_reliability_equipment_readiness(
            status="available", calibration_due_at=now.replace(day=8),
            maintenance_due_at=now.replace(day=9), now=now,
        )

    def test_offset_aware_timestamps_are_normalized_to_utc(self):
        local_time = datetime(2026, 12, 7, 18, 0, tzinfo=timezone(timedelta(hours=8)))
        self.assertEqual(_as_utc(local_time), datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc))

    def test_naive_legacy_expiry_timestamps_are_interpreted_as_utc(self):
        now = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
        with self.assertRaises(HTTPException):
            _validate_reliability_equipment_readiness(
                status="available", calibration_due_at=now.replace(tzinfo=None),
                maintenance_due_at=None, now=now,
            )


class ReliabilityEvidenceImmutabilityTests(unittest.TestCase):
    def _mark_report_persisted(self, report):
        for attribute in report.__mapper__.column_attrs:
            set_committed_value(report, attribute.key, getattr(report, attribute.key))

    def test_report_snapshot_changes_are_rejected_but_lifecycle_updates_are_allowed(self):
        report = LaboratoryReliabilityReport(
            report_code="REL-TEST-001",
            version=1,
            study_id=9,
            status="draft",
            content={"observations": []},
            snapshot_sha256="a" * 64,
            created_by=4,
        )
        self._mark_report_persisted(report)
        report.status = "technical_review"
        _guard_reliability_report_snapshot_update(None, None, report)

        report.content = {"observations": [{"id": 1}]}
        with self.assertRaisesRegex(ValueError, "snapshot are immutable"):
            _guard_reliability_report_snapshot_update(None, None, report)

    def test_report_lifecycle_rejects_skipped_and_terminal_state_reversals(self):
        cases = (
            ("draft", "approved"),
            ("draft", "superseded"),
            ("technically_reviewed", "draft"),
            ("approved", "draft"),
            ("superseded", "approved"),
        )
        for old_status, new_status in cases:
            report = LaboratoryReliabilityReport(
                report_code="REL-TEST-TRANSITION",
                version=1,
                study_id=9,
                status=old_status,
                content={"observations": []},
                snapshot_sha256="a" * 64,
                created_by=4,
            )
            self._mark_report_persisted(report)
            report.status = new_status
            with self.subTest(old_status=old_status, new_status=new_status):
                with self.assertRaisesRegex(ValueError, "Invalid reliability report lifecycle transition"):
                    _guard_reliability_report_snapshot_update(None, None, report)

    def test_report_lifecycle_allows_review_rejection_and_supersession_paths(self):
        for old_status, new_status in (
            ("technical_review", "draft"),
            ("technical_review", "technically_reviewed"),
            ("technically_reviewed", "approved"),
            ("approved", "superseded"),
        ):
            report = LaboratoryReliabilityReport(
                report_code="REL-TEST-VALID-TRANSITION",
                version=1,
                study_id=9,
                status=old_status,
                content={"observations": []},
                snapshot_sha256="a" * 64,
                created_by=4,
            )
            self._mark_report_persisted(report)
            report.status = new_status
            with self.subTest(old_status=old_status, new_status=new_status):
                _guard_reliability_report_snapshot_update(None, None, report)

    def test_nested_report_snapshot_mutations_are_detected_and_rejected(self):
        report = LaboratoryReliabilityReport(
            report_code="REL-TEST-002",
            version=1,
            study_id=10,
            status="draft",
            content={"observations": [{"measurements": {"voltage": 1.2}}]},
            snapshot_sha256="c" * 64,
            created_by=5,
        )
        self._mark_report_persisted(report)
        report.content["observations"][0]["measurements"]["voltage"] = 1.3
        with self.assertRaisesRegex(ValueError, "snapshot are immutable"):
            _guard_reliability_report_snapshot_update(None, None, report)

    def test_report_identity_and_snapshot_fields_cannot_be_changed(self):
        report = LaboratoryReliabilityReport(
            report_code="REL-TEST-001",
            version=1,
            study_id=9,
            status="draft",
            content={"observations": []},
            snapshot_sha256="a" * 64,
            created_by=4,
        )
        self._mark_report_persisted(report)
        report.snapshot_sha256 = "b" * 64
        with self.assertRaisesRegex(ValueError, "snapshot are immutable"):
            _guard_reliability_report_snapshot_update(None, None, report)

    def test_report_history_cannot_be_deleted(self):
        with self.assertRaisesRegex(ValueError, "cannot be deleted|cannot be deleted"):
            _block_reliability_report_delete(None, None, SimpleNamespace(id=11))

    def test_report_snapshot_immutability_hooks_are_registered(self):
        self.assertTrue(event.contains(
            LaboratoryReliabilityReport,
            "before_update",
            _guard_reliability_report_snapshot_update,
        ))
        self.assertTrue(event.contains(
            LaboratoryReliabilityReport,
            "before_delete",
            _block_reliability_report_delete,
        ))

    def _notice(self):
        notice = LaboratoryReliabilityReportNotice(
            original_report_id=1, replacement_report_id=2,
            original_delivery_id=3, recipient_name="Customer A",
            channel="email", status="pending_notification",
        )
        for attribute in notice.__mapper__.column_attrs:
            set_committed_value(notice, attribute.key, getattr(notice, attribute.key))
        return notice

    def test_notice_identity_is_immutable_and_notification_is_one_time(self):
        notice = self._notice()
        notice.status = "notified"
        notice.notified_at = datetime(2026, 12, 5, tzinfo=timezone.utc)
        notice.notification_evidence_reference = "MAIL-001"
        notice.notified_by = 7
        _guard_reliability_notice_update(None, None, notice)

        tampered = self._notice()
        tampered.recipient_email = "attacker@example.com"
        with self.assertRaisesRegex(ValueError, "identity is immutable"):
            _guard_reliability_notice_update(None, None, tampered)

    def test_notice_acknowledgement_and_replacement_delivery_are_controlled(self):
        notice = self._notice()
        notice.status = "notified"
        notice.notified_at = datetime(2026, 12, 5, tzinfo=timezone.utc)
        notice.notification_evidence_reference = "MAIL-001"
        notice.notified_by = 7
        _guard_reliability_notice_update(None, None, notice)

        for attribute in notice.__mapper__.column_attrs:
            set_committed_value(notice, attribute.key, getattr(notice, attribute.key))
        notice.status = "acknowledged"
        notice.acknowledged_at = datetime(2026, 12, 5, tzinfo=timezone.utc)
        notice.acknowledgement_reference = "REPLY-001"
        notice.acknowledged_by = 8
        notice.replacement_delivery_id = 12
        _guard_reliability_notice_update(None, None, notice)

        for attribute in notice.__mapper__.column_attrs:
            set_committed_value(notice, attribute.key, getattr(notice, attribute.key))
        notice.replacement_delivery_id = 13
        with self.assertRaisesRegex(ValueError, "linked once"):
            _guard_reliability_notice_update(None, None, notice)

    def test_replacement_delivery_cannot_be_linked_before_notification(self):
        notice = self._notice()
        notice.replacement_delivery_id = 55
        with self.assertRaisesRegex(ValueError, "after customer notification"):
            _guard_reliability_notice_update(None, None, notice)

    def test_notice_lifecycle_rejects_skipped_or_reversed_transitions(self):
        skipped = self._notice()
        skipped.status = "acknowledged"
        skipped.acknowledged_at = datetime(2026, 12, 5, tzinfo=timezone.utc)
        skipped.acknowledgement_reference = "REPLY-002"
        skipped.acknowledged_by = 8
        with self.assertRaisesRegex(ValueError, "invalid lifecycle transition"):
            _guard_reliability_notice_update(None, None, skipped)

        reversed_notice = self._notice()
        reversed_notice.status = "notified"
        reversed_notice.notified_at = datetime(2026, 12, 5, tzinfo=timezone.utc)
        reversed_notice.notification_evidence_reference = "MAIL-002"
        reversed_notice.notified_by = 7
        _guard_reliability_notice_update(None, None, reversed_notice)
        for attribute in reversed_notice.__mapper__.column_attrs:
            set_committed_value(
                reversed_notice, attribute.key, getattr(reversed_notice, attribute.key)
            )
        reversed_notice.status = "pending_notification"
        with self.assertRaisesRegex(ValueError, "invalid lifecycle transition"):
            _guard_reliability_notice_update(None, None, reversed_notice)

    def test_notice_notification_evidence_cannot_be_rewritten_after_notification(self):
        notice = self._notice()
        notice.status = "notified"
        notice.notified_at = datetime(2026, 12, 5, tzinfo=timezone.utc)
        notice.notification_evidence_reference = "MAIL-003"
        notice.notified_by = 7
        _guard_reliability_notice_update(None, None, notice)
        for attribute in notice.__mapper__.column_attrs:
            set_committed_value(notice, attribute.key, getattr(notice, attribute.key))
        notice.notification_evidence_reference = "MAIL-TAMPERED"
        with self.assertRaisesRegex(ValueError, "lifecycle transition"):
            _guard_reliability_notice_update(None, None, notice)

    def test_notice_immutability_hooks_are_registered_and_delete_is_blocked(self):
        self.assertTrue(event.contains(
            LaboratoryReliabilityReportNotice,
            "before_update",
            _guard_reliability_notice_update,
        ))
        self.assertTrue(event.contains(
            LaboratoryReliabilityReportNotice,
            "before_delete",
            _block_reliability_notice_delete,
        ))
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_reliability_notice_delete(None, None, SimpleNamespace(id=1))

    def test_report_delivery_evidence_rejects_orm_updates_and_deletes(self):
        delivery = SimpleNamespace(id=8)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_reliability_delivery_mutation(None, None, delivery)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_reliability_delivery_delete(None, None, delivery)

    def test_report_delivery_immutability_hooks_are_registered(self):
        self.assertTrue(event.contains(
            LaboratoryReliabilityReportDelivery,
            "before_update",
            _block_reliability_delivery_mutation,
        ))
        self.assertTrue(event.contains(
            LaboratoryReliabilityReportDelivery,
            "before_delete",
            _block_reliability_delivery_delete,
        ))

    def test_issued_pdf_artifacts_reject_orm_updates_and_deletes(self):
        artifact = SimpleNamespace(id=7)
        with self.assertRaisesRegex(ValueError, "immutable"):
            _block_reliability_artifact_mutation(None, None, artifact)
        with self.assertRaisesRegex(ValueError, "immutable"):
            _block_reliability_artifact_delete(None, None, artifact)

    def test_issued_pdf_artifact_immutability_hooks_are_registered(self):
        self.assertTrue(event.contains(
            LaboratoryReliabilityReportArtifact,
            "before_update",
            _block_reliability_artifact_mutation,
        ))
        self.assertTrue(event.contains(
            LaboratoryReliabilityReportArtifact,
            "before_delete",
            _block_reliability_artifact_delete,
        ))


class ReliabilityObservationImmutabilityTests(unittest.TestCase):
    def test_original_observation_rejects_orm_updates_and_deletes(self):
        observation = SimpleNamespace(id=17, result="pass", notes="原始记录")
        with self.assertRaisesRegex(ValueError, "controlled correction workflow"):
            _block_reliability_observation_mutation(None, None, observation)
        with self.assertRaisesRegex(ValueError, "permanent laboratory evidence"):
            _block_reliability_observation_delete(None, None, observation)

    def test_observation_immutability_hooks_are_registered(self):
        self.assertTrue(event.contains(
            LaboratoryReliabilityObservation, "before_update",
            _block_reliability_observation_mutation,
        ))
        self.assertTrue(event.contains(
            LaboratoryReliabilityObservation, "before_delete",
            _block_reliability_observation_delete,
        ))


class ReliabilityCorrectionLockOrderTests(unittest.IsolatedAsyncioTestCase):
    async def test_correction_source_locks_sample_then_study_then_observation(self):
        sample = SimpleNamespace(id=3)
        study = SimpleNamespace(id=17, sample_id=3)
        observation = SimpleNamespace(id=29, study_id=17)
        correction = SimpleNamespace(observation_id=29)

        class FakeDB:
            def __init__(self):
                self.lock_order = []

            async def get(self, model, record_id):
                if model is LaboratoryReliabilityObservation:
                    return observation
                if model is LaboratoryReliabilityStudy:
                    return study
                raise AssertionError(model)

            async def scalar(self, statement):
                sql = str(statement).lower()
                if "from samples" in sql:
                    self.lock_order.append("sample")
                    return sample
                if "laboratory_reliability_studies" in sql:
                    self.lock_order.append("study")
                    return study
                if "laboratory_reliability_observations" in sql:
                    self.lock_order.append("observation")
                    return observation
                raise AssertionError(sql)

        db = FakeDB()
        locked_study, locked_observation = await _lock_reliability_correction_source(db, correction)
        self.assertIs(locked_study, study)
        self.assertIs(locked_observation, observation)
        self.assertEqual(db.lock_order, ["sample", "study", "observation"])

    async def test_correction_source_rejects_observation_reparented_while_waiting(self):
        sample = SimpleNamespace(id=3)
        study = SimpleNamespace(id=17, sample_id=3)
        observation = SimpleNamespace(id=29, study_id=18)
        correction = SimpleNamespace(observation_id=29)

        class FakeDB:
            async def get(self, model, record_id):
                if model is LaboratoryReliabilityObservation:
                    return SimpleNamespace(id=29, study_id=17)
                if model is LaboratoryReliabilityStudy:
                    return study
                raise AssertionError(model)

            async def scalar(self, statement):
                sql = str(statement).lower()
                if "from samples" in sql:
                    return sample
                if "laboratory_reliability_studies" in sql:
                    return study
                if "laboratory_reliability_observations" in sql:
                    return observation
                raise AssertionError(sql)

        with self.assertRaises(HTTPException) as context:
            await _lock_reliability_correction_source(FakeDB(), correction)
        self.assertEqual(context.exception.status_code, 409)


class LaboratoryReliabilityPlanTests(unittest.TestCase):
    def test_pending_sample_custody_transfer_blocks_reliability_testing(self):
        _validate_no_pending_sample_custody_transfer(False)
        with self.assertRaises(HTTPException) as context:
            _validate_no_pending_sample_custody_transfer(True)
        self.assertEqual(context.exception.status_code, 409)

    def test_reliability_readiness_gates_lock_specification_method_and_equipment(self):
        from sqlalchemy.dialects import postgresql

        queries = [
            (_locked_reliability_specification_query(3, "REV-B"), "IC_OPTOCOUPLER_SPECIFICATIONS"),
            (_locked_reliability_method_query(8), "CONTROLLED_DOCUMENTS"),
            (_locked_reliability_equipment_query(12), "EQUIPMENT"),
        ]
        for query, table in queries:
            sql = str(query.compile(dialect=postgresql.dialect())).upper()
            with self.subTest(table=table):
                self.assertIn("FOR UPDATE", sql)
                self.assertIn(table, sql)

    def test_reliability_notice_report_pair_locks_in_version_order(self):
        from sqlalchemy.dialects import postgresql

        sql = str(_locked_reliability_notice_reports_query({52, 41}).compile(
            dialect=postgresql.dialect()
        )).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("ORDER BY", sql)
        self.assertIn("VERSION", sql)
        self.assertIn("ID", sql)

    def test_study_and_report_lifecycle_queries_use_database_row_locks(self):
        from sqlalchemy.dialects import postgresql

        study_sql = str(_locked_reliability_study_for_sample_query(sample_id=3, study_id=41).compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )).upper()
        report_sql = str(_locked_reliability_report_query(52).compile(
            dialect=postgresql.dialect()
        )).upper()
        self.assertIn("FOR UPDATE", study_sql)
        self.assertIn("LABORATORY_RELIABILITY_STUDIES", study_sql)
        self.assertIn("SAMPLE_ID = 3", study_sql)
        self.assertIn("ID = 41", study_sql)
        self.assertIn("FOR UPDATE", report_sql)
        self.assertIn("LABORATORY_RELIABILITY_REPORTS", report_sql)
        series_sql = str(_locked_reliability_report_series_query("REL-2026-001").compile(
            dialect=postgresql.dialect()
        )).upper()
        self.assertIn("FOR UPDATE", series_sql)
        self.assertIn("ORDER BY", series_sql)
        self.assertIn("REPORT_CODE", series_sql)
        self.assertIn("VERSION", series_sql)

    def test_open_reliability_studies_cannot_overallocate_received_specimens(self):
        _validate_reliability_sample_allocation(20, 0, 12)
        _validate_reliability_sample_allocation(20, 12, 8)
        with self.assertRaises(HTTPException) as raised:
            _validate_reliability_sample_allocation(20, 13, 8)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("最多可分配 7 pcs", raised.exception.detail)

    def test_reliability_allocation_is_scoped_to_approved_aliquot(self):
        _validate_reliability_aliquot_allocation(10, 4, 6)
        with self.assertRaises(HTTPException):
            _validate_reliability_aliquot_allocation(10, 5, 6)

    def test_unaliquoted_reliability_allocation_excludes_all_prepared_aliquots(self):
        _validate_reliability_unaliquoted_allocation(30, 20, 5, 5)
        with self.assertRaises(HTTPException):
            _validate_reliability_unaliquoted_allocation(30, 20, 6, 5)

    def test_reliability_study_cannot_overlap_whole_sample_or_target_aliquot_retention(self):
        _validate_reliability_retention_conflict(False, False)
        for whole, target in [(True, False), (False, True), (True, True)]:
            with self.subTest(whole=whole, target=target):
                with self.assertRaises(HTTPException):
                    _validate_reliability_retention_conflict(whole, target)

    def test_reliability_study_can_reference_an_aliquot(self):
        payload = ReliabilityStudyCreate(
            study_number="REL-2026-ALIQUOT", sample_id=1, aliquot_id=9, product_id=1,
            sample_quantity=3, test_standard="IEC 60749", test_type="temperature_cycle",
            stress_conditions={"cycles": 100}, planned_duration_hours=100,
            planned_observation_hours=[0, 100], specification_revision="A",
            equipment_id=1, method_document_id=1, method_version="1.0",
        )
        self.assertEqual(payload.aliquot_id, 9)
        legacy_payload = ReliabilityStudyCreate(
            study_number="REL-2026-LEGACY", sample_id=1, product_id=1,
            sample_quantity=3, test_standard="IEC 60749", test_type="temperature_cycle",
            stress_conditions={"cycles": 100}, planned_duration_hours=100,
            planned_observation_hours=[0, 100], specification_revision="A",
            equipment_id=1, method_document_id=1, method_version="1.0",
        )
        self.assertIsNone(legacy_payload.aliquot_id)
        legacy_payload = ReliabilityStudyCreate(
            study_number="REL-2026-LEGACY", sample_id=1, product_id=1,
            sample_quantity=3, test_standard="IEC 60749", test_type="temperature_cycle",
            stress_conditions={"cycles": 100}, planned_duration_hours=100,
            planned_observation_hours=[0, 100], specification_revision="A",
            equipment_id=1, method_document_id=1, method_version="1.0",
        )
        self.assertIsNone(legacy_payload.aliquot_id)

    def test_invalid_reliability_specimen_allocation_is_rejected(self):
        for received, reserved, requested in [(0, 0, 1), (10, -1, 2), (10, 0, 0)]:
            with self.subTest(received=received, reserved=reserved, requested=requested):
                with self.assertRaises(HTTPException):
                    _validate_reliability_sample_allocation(received, reserved, requested)

    def test_schedule_must_be_sorted_unique_and_inside_duration(self):
        payload = ReliabilityStudyCreate(
            study_number="REL-2026-001", sample_id=1, product_id=1,
            sample_quantity=3, test_standard="IEC 60749", test_type="temperature_cycle",
            stress_conditions={"low_temperature_c": -40, "high_temperature_c": 125, "cycles": 500},
            planned_duration_hours=1000, planned_observation_hours=[0, 168, 500, 1000],
            specification_revision="A", equipment_id=1, method_document_id=1, method_version="1.0",
        )
        self.assertEqual(payload.planned_observation_hours, [0, 168, 500, 1000])

    def test_schedule_outside_duration_is_rejected(self):
        with self.assertRaises(ValueError):
            ReliabilityStudyCreate(
                study_number="REL-2026-002", sample_id=1, product_id=1,
                sample_quantity=3, test_standard="IEC 60749", test_type="temperature_cycle",
                stress_conditions={"cycles": 100}, planned_duration_hours=100,
                planned_observation_hours=[0, 101], specification_revision="A",
                equipment_id=1, method_document_id=1, method_version="1.0",
            )

    def test_csv_rows_keep_physical_source_line_and_parse_json_measurements(self):
        headers = ["序列号", "观察时间(h)", "判定", "测量数据", "备注"]
        rows = [
            ["U001", 0, "PASS", '{"CTR": 85.2, "VCE": 1.1}', "初始测试"],
            [],
            ["U001", 168, "FAIL", '{"CTR": 42.1}', "中间检查"],
        ]
        parsed = _parse_reliability_rows(headers, rows, {
            "unit_identifier": "序列号",
            "observation_time_hours": "观察时间(h)",
            "result": "判定",
            "measurements": "测量数据",
            "notes": "备注",
        })
        self.assertEqual([row["source_row"] for row in parsed], [2, 4])
        self.assertEqual(parsed[0]["result"], "pass")
        self.assertEqual(parsed[0]["measurements"]["CTR"], 85.2)
        self.assertEqual(parsed[1]["result"], "fail")
        self.assertEqual(parsed[1]["notes"], "中间检查")

    def test_bad_verdict_and_non_json_measurements_are_rejected_per_row(self):
        parsed = _parse_reliability_rows(
            ["unit_identifier", "observation_time_hours", "result", "measurements"],
            [["U001", 24, "UNKNOWN", "{bad json}"]],
            {},
        )
        self.assertTrue(parsed[0]["errors"])


    def test_interruption_and_resume_require_a_meaningful_reason(self):
        payload = ReliabilityInterruptionRequest(reason="设备温度控制异常，已停止试验并隔离设备")
        self.assertIn("设备温度控制异常", payload.reason)
        with self.assertRaises(ValueError):
            ReliabilityInterruptionRequest(reason="故障")


    def test_report_review_requires_a_meaningful_decision_note(self):
        payload = ReliabilityReportDecision(decision="accepted", notes="试验数据及原始文件追溯完整")
        self.assertEqual(payload.decision, "accepted")
        with self.assertRaises(ValueError):
            ReliabilityReportDecision(decision="accepted", notes=" ")

    def test_reliability_report_revision_requires_meaningful_reason(self):
        payload = ReliabilityReportRevisionRequest(reason="更正报告中的试验条件描述并补充客户确认依据")
        self.assertIn("试验条件", payload.reason)
        with self.assertRaises(ValueError):
            ReliabilityReportRevisionRequest(reason="修订")

    def test_unapproved_reliability_report_cannot_be_exported_as_formal_pdf(self):
        report = SimpleNamespace(status="draft", content={}, snapshot_sha256="")
        with self.assertRaises(HTTPException) as context:
            _build_reliability_report_pdf(report)
        self.assertEqual(context.exception.status_code, 409)

    def test_reliability_completion_rejects_unplanned_extra_timepoints(self):
        observations = [
            SimpleNamespace(unit_identifier="U001", observation_time_hours=0, result="pass"),
            SimpleNamespace(unit_identifier="U001", observation_time_hours=168, result="pass"),
            SimpleNamespace(unit_identifier="U001", observation_time_hours=336, result="pass"),
        ]
        with self.assertRaises(HTTPException) as extra:
            _validate_reliability_completion_observations(observations, 1, [0, 168])
        self.assertEqual(extra.exception.status_code, 409)

    def test_reliability_completion_accepts_exact_planned_unit_timepoint_matrix(self):
        observations = [
            SimpleNamespace(unit_identifier="U001", observation_time_hours=0, result="pass"),
            SimpleNamespace(unit_identifier="U001", observation_time_hours=168, result="pass"),
            SimpleNamespace(unit_identifier="U002", observation_time_hours=0, result="pass"),
            SimpleNamespace(unit_identifier="U002", observation_time_hours=168, result="pass"),
        ]
        _validate_reliability_completion_observations(observations, 2, [0, 168])

    def test_reliability_completion_rejects_invalid_plan_and_observation_values(self):
        valid = [SimpleNamespace(unit_identifier="U001", observation_time_hours=0, result="pass")]
        for quantity, plan in ((0, [0]), (1, []), (1, [0, 0]), (1, [168, 0]), (1, [float("nan")])):
            with self.subTest(quantity=quantity, plan=plan):
                with self.assertRaises(HTTPException) as ctx:
                    _validate_reliability_completion_observations(valid, quantity, plan)
                self.assertEqual(ctx.exception.status_code, 409)

        for changes in (
            {"unit_identifier": " "},
            {"observation_time_hours": float("inf")},
            {"observation_time_hours": float("nan")},
            {"result": "pending"},
        ):
            row = SimpleNamespace(unit_identifier="U001", observation_time_hours=0, result="pass")
            for key, value in changes.items():
                setattr(row, key, value)
            with self.subTest(changes=changes):
                with self.assertRaises(HTTPException) as ctx:
                    _validate_reliability_completion_observations([row], 1, [0])
                self.assertEqual(ctx.exception.status_code, 409)

    def test_reliability_report_snapshot_checks_counts_ids_and_source_traceability(self):
        content = {
            "study": {"id": 7},
            "pass_count": 1,
            "fail_count": 0,
            "observations": [{
                "id": 11, "unit_identifier": "U001",
                "observation_time_hours": 168, "result": "pass",
                "measurement_time_basis": "source_export",
                "measurements": {"CTR": 82.5},
                "import_batch_id": 4, "source_file_row": 2,
                "source_filename": "reliability.csv",
                "source_file_sha256": "a" * 64,
            }],
            "events": [{"id": 21, "event_type": "started"}],
        }
        import hashlib
        import json
        digest = hashlib.sha256(json.dumps(
            content, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        report = SimpleNamespace(study_id=7, content=content, snapshot_sha256=digest)
        self.assertEqual(_validate_reliability_report_snapshot(report), digest)

        empty_content = {
            "study": {"id": 7}, "pass_count": 0, "fail_count": 0,
            "observations": [], "events": [{"id": 21, "event_type": "started"}],
        }
        empty_digest = hashlib.sha256(json.dumps(
            empty_content, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        empty_report = SimpleNamespace(study_id=7, content=empty_content, snapshot_sha256=empty_digest)
        with self.assertRaises(HTTPException) as empty_observations:
            _validate_reliability_report_snapshot(empty_report)
        self.assertEqual(empty_observations.exception.status_code, 409)

        content["pass_count"] = 0
        report.snapshot_sha256 = hashlib.sha256(json.dumps(
            content, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        with self.assertRaises(HTTPException) as mismatch:
            _validate_reliability_report_snapshot(report)
        self.assertEqual(mismatch.exception.status_code, 409)

        content["pass_count"] = 1
        content["observations"].append(dict(content["observations"][0]))
        report.snapshot_sha256 = hashlib.sha256(json.dumps(
            content, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        with self.assertRaises(HTTPException) as duplicate:
            _validate_reliability_report_snapshot(report)
        self.assertEqual(duplicate.exception.status_code, 409)

        content["observations"] = [{
            "id": 11, "unit_identifier": "U001",
            "observation_time_hours": 168, "result": "pass",
            "measurements": {"CTR": 82.5},
            "import_batch_id": 4, "source_file_row": None,
            "source_filename": "reliability.csv",
            "source_file_sha256": "a" * 64,
        }]
        report.snapshot_sha256 = hashlib.sha256(json.dumps(
            content, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        with self.assertRaises(HTTPException) as provenance:
            _validate_reliability_report_snapshot(report)
        self.assertEqual(provenance.exception.status_code, 409)

        content["observations"] = [{
            "id": 12, "unit_identifier": "U002",
            "observation_time_hours": 336, "result": "pass",
            "measurements": {"CTR": 81.2},
            "import_batch_id": 4, "source_file_row": 3,
            "source_filename": "reliability.csv",
            "source_file_sha256": "g" * 64,
        }]
        report.snapshot_sha256 = hashlib.sha256(json.dumps(
            content, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")).hexdigest()
        with self.assertRaises(HTTPException) as invalid_hash:
            _validate_reliability_report_snapshot(report)
        self.assertEqual(invalid_hash.exception.status_code, 409)

    def test_reliability_report_snapshot_rejects_missing_or_unknown_measurement_time_basis(self):
        import hashlib
        import json

        content = {
            "study": {"id": 7}, "pass_count": 1, "fail_count": 0,
            "observations": [{
                "id": 11, "unit_identifier": "U001",
                "observation_time_hours": 168, "result": "pass",
                "measurements": {"CTR": 82.5},
                "measurement_time_basis": "source_export",
                "import_batch_id": 4, "source_file_row": 2,
                "source_filename": "reliability.csv",
                "source_file_sha256": "a" * 64,
            }],
            "events": [{"id": 21, "event_type": "started"}],
        }

        def report_for():
            digest = hashlib.sha256(json.dumps(
                content, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")).hexdigest()
            return SimpleNamespace(study_id=7, content=content, snapshot_sha256=digest)

        self.assertEqual(len(_validate_reliability_report_snapshot(report_for())), 64)
        for invalid_basis in (None, "", "future_timestamp_guess", "source_export "):
            content["observations"][0]["measurement_time_basis"] = invalid_basis
            with self.subTest(measurement_time_basis=invalid_basis):
                with self.assertRaises(HTTPException) as ctx:
                    _validate_reliability_report_snapshot(report_for())
                self.assertEqual(ctx.exception.status_code, 409)

    def test_reliability_report_snapshot_rejects_duplicate_or_mixed_import_provenance(self):
        import hashlib
        import json

        base_row = {
            "id": 11, "unit_identifier": "U001",
            "observation_time_hours": 168, "result": "pass",
            "measurement_time_basis": "source_export",
            "measurements": {"CTR": 82.5},
            "import_batch_id": 4, "source_file_row": 2,
            "source_filename": "reliability.csv",
            "source_file_sha256": "a" * 64,
        }
        content = {
            "study": {"id": 7}, "pass_count": 2, "fail_count": 0,
            "observations": [
                dict(base_row),
                {**base_row, "id": 12, "unit_identifier": "U002"},
            ],
            "events": [{"id": 21, "event_type": "started"}],
        }

        def report_for(snapshot):
            digest = hashlib.sha256(json.dumps(
                snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")).hexdigest()
            return SimpleNamespace(study_id=7, content=snapshot, snapshot_sha256=digest)

        with self.assertRaises(HTTPException) as duplicate_source:
            _validate_reliability_report_snapshot(report_for(content))
        self.assertEqual(duplicate_source.exception.status_code, 409)

        content["observations"][1]["source_file_row"] = 3
        content["observations"][1]["source_file_sha256"] = "b" * 64
        with self.assertRaises(HTTPException) as mixed_source:
            _validate_reliability_report_snapshot(report_for(content))
        self.assertEqual(mixed_source.exception.status_code, 409)

        content["observations"][1]["source_file_sha256"] = "a" * 64
        self.assertEqual(
            _validate_reliability_report_snapshot(report_for(content)),
            report_for(content).snapshot_sha256,
        )


    def test_reliability_revision_must_bind_exact_predecessor_snapshot(self):
        predecessor = SimpleNamespace(
            id=10, report_code="REL-001-RPT", study_id=7,
            version=1, snapshot_sha256="a" * 64,
        )
        revised = SimpleNamespace(
            id=11, report_code="REL-001-RPT", study_id=7,
            version=2, supersedes_report_id=10,
            content={"revision": {
                "report_id": 10, "report_code": "REL-001-RPT",
                "version": 1, "previous_snapshot_sha256": "a" * 64,
            }},
        )
        _validate_reliability_revision_link(revised, predecessor)
        revised.content["revision"]["previous_snapshot_sha256"] = "b" * 64
        with self.assertRaises(HTTPException) as mismatch:
            _validate_reliability_revision_link(revised, predecessor)
        self.assertEqual(mismatch.exception.status_code, 409)
        revised.content["revision"]["previous_snapshot_sha256"] = "a" * 64
        revised.study_id = 8
        with self.assertRaises(HTTPException) as study_mismatch:
            _validate_reliability_revision_link(revised, predecessor)
        self.assertEqual(study_mismatch.exception.status_code, 409)

    def test_revision_snapshot_explicitly_declares_observation_data_unchanged(self):
        original = SimpleNamespace(id=10, report_code="REL-001-RPT", version=1)
        source = {"observations": [{"unit_identifier": "U001", "result": "pass"}]}
        revised = _build_reliability_revision_content(source, original, "修正报告封面中的客户联系信息并保留原始结果", datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(revised["observations"], source["observations"])
        self.assertFalse(revised["revision"]["observation_data_changed"])
        self.assertEqual(revised["revision"]["revision_scope"], "report_metadata_only")
        self.assertNotIn("revision", source)



    def test_correction_request_requires_reason_and_evidence(self):
        payload = ReliabilityObservationCorrectionCreate(
            observation_id=12, field_name="measurements.CTR",
            proposed_value=85.5, reason="复核原始仪器导出文件后确认录入值错误",
            evidence_reference="原始测试文件 SHA256:abc123",
        )
        self.assertEqual(payload.field_name, "measurements.CTR")
        with self.assertRaises(ValueError):
            ReliabilityObservationCorrectionCreate(
                observation_id=12, field_name="result", proposed_value="pass",
                reason="太短", evidence_reference="EV-001",
            )
        with self.assertRaises(ValueError):
            ReliabilityObservationCorrectionCreate(
                observation_id=12, field_name="result", proposed_value="pass",
                reason="原始记录复核确认该结果需要更正", evidence_reference=" ",
            )

    def test_only_approved_correction_changes_new_snapshot_not_original(self):
        original = SimpleNamespace(id=20, report_code="REL-020-RPT", version=1)
        source = {"pass_count": 1, "fail_count": 0, "observations": [
            {"id": 12, "unit_identifier": "U001", "result": "pass", "measurements": {"CTR": 80.0}, "notes": None}
        ]}
        correction = SimpleNamespace(
            id=31, observation_id=12, field_name="measurements.CTR",
            original_value=80.0, proposed_value=85.5,
            reason="复核原始测试文件确认该测量值录入错误",
            evidence_reference="RAW-EXPORT-SHA256-001",
            requested_by=1, reviewed_by=2, approved_by=3,
            nonconformity_id=None, impact_assessment_status="assessed_no_additional_nc",
            impact_assessment_decision="no_additional_nc",
            impact_assessment_notes="已评估测量偏差不改变符合性结论",
            impact_assessment_evidence_reference="TECH-REVIEW-001",
            impact_assessed_by=4, impact_assessed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        revised = _apply_approved_reliability_corrections(
            source, [correction], original, "依据原始测试文件更正 CTR 数值",
            datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(source["observations"][0]["measurements"]["CTR"], 80.0)
        self.assertEqual(revised["observations"][0]["measurements"]["CTR"], 85.5)
        self.assertEqual(revised["applied_data_corrections"][0]["correction_id"], 31)
        self.assertTrue(revised["revision"]["observation_data_changed"])
        self.assertEqual(revised["revision"]["revision_scope"], "controlled_data_correction")
        self.assertEqual(revised["pass_count"], 1)
        self.assertEqual(revised["fail_count"], 0)

    def test_pass_to_fail_correction_recalculates_report_and_preserves_source(self):
        original = SimpleNamespace(id=21, report_code="REL-021-RPT", version=1)
        source = {"pass_count": 1, "fail_count": 0, "observations": [
            {"id": 13, "unit_identifier": "U002", "result": "pass", "measurements": {"CTR": 82.0}, "notes": None}
        ]}
        correction = SimpleNamespace(
            id=33, observation_id=13, field_name="result",
            original_value="pass", proposed_value="fail",
            reason="复核测试系统原始导出记录确认判定应为失败",
            evidence_reference="RAW-EXPORT-SHA256-003",
            requested_by=1, reviewed_by=2, approved_by=3,
            nonconformity_id=88, impact_assessment_status="assessed_existing_nc",
            impact_assessment_decision="existing_nc_sufficient",
            impact_assessment_notes="已关联观察记录对应的不符合项并纳入调查处置",
            impact_assessment_evidence_reference="NC-CASE-088",
            impact_assessed_by=4, impact_assessed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        revised = _apply_approved_reliability_corrections(
            source, [correction], original, "更正可靠性观察判定", datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(source["observations"][0]["result"], "pass")
        self.assertEqual(revised["observations"][0]["result"], "fail")
        self.assertEqual(revised["pass_count"], 0)
        self.assertEqual(revised["fail_count"], 1)
        self.assertEqual(revised["applied_data_corrections"][0]["nonconformity_id"], 88)
        self.assertEqual(revised["applied_data_corrections"][0]["impact_assessment_decision"], "existing_nc_sufficient")

    def test_fail_to_pass_correction_keeps_source_and_existing_nc_reference(self):
        original = SimpleNamespace(id=22, report_code="REL-022-RPT", version=1)
        source = {"pass_count": 0, "fail_count": 1, "observations": [
            {"id": 14, "unit_identifier": "U003", "result": "fail", "measurements": {"CTR": 39.2}, "notes": None}
        ]}
        correction = SimpleNamespace(
            id=34, observation_id=14, field_name="result",
            original_value="fail", proposed_value="pass",
            reason="复核原始测试系统记录确认该样品判定为通过",
            evidence_reference="RAW-EXPORT-SHA256-004",
            requested_by=1, reviewed_by=2, approved_by=3,
            nonconformity_id=89, impact_assessment_status="follow_up_required",
            impact_assessment_decision="follow_up_required",
            impact_assessment_notes="原不符合项不自动关闭，质量负责人仍需确认调查及处置影响",
            impact_assessment_evidence_reference="NC-FOLLOWUP-089",
            impact_assessed_by=4, impact_assessed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        revised = _apply_approved_reliability_corrections(
            source, [correction], original, "受控更正可靠性结果", datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(source["observations"][0]["result"], "fail")
        self.assertEqual(revised["observations"][0]["result"], "pass")
        self.assertEqual(revised["pass_count"], 1)
        self.assertEqual(revised["fail_count"], 0)
        self.assertEqual(revised["applied_data_corrections"][0]["nonconformity_id"], 89)
        self.assertEqual(revised["applied_data_corrections"][0]["impact_assessment_status"], "follow_up_required")

    def test_reliability_nonconformity_requires_containment_before_progress(self):
        with self.assertRaises(HTTPException) as context:
            _validate_optocoupler_nc_transition(
                target_status="investigating", immediate_action=None,
                root_cause=None, corrective_action=None, effectiveness_check=None,
                created_by=1, actor_id=2, laboratory_reliability_observation_id=12,
            )
        self.assertEqual(context.exception.status_code, 422)

    def test_reliability_nonconformity_closure_requires_independent_effectiveness(self):
        common = dict(
            target_status="closed", immediate_action="已隔离相关客户样品并暂停报告",
            root_cause="确认测试夹具接触异常导致误判", corrective_action="更换夹具并重新培训操作人员",
            effectiveness_check="连续三批验证结果符合要求", created_by=1, actor_id=3,
            laboratory_reliability_observation_id=12, effectiveness_outcome="passed",
            effectiveness_evidence_reference="VERIFY-REL-NC-012",
        )
        with self.assertRaises(HTTPException) as context:
            _validate_optocoupler_nc_transition(**common, effectiveness_verified_by=3)
        self.assertEqual(context.exception.status_code, 403)
        with self.assertRaises(HTTPException) as context:
            _validate_optocoupler_nc_transition(**{**common, "actor_id": 1}, effectiveness_verified_by=2)
        self.assertEqual(context.exception.status_code, 403)
        _validate_optocoupler_nc_transition(**common, effectiveness_verified_by=2)

    def test_approved_correction_audit_preserves_full_before_after_and_review_chain(self):
        correction = SimpleNamespace(
            report_id=10, observation_id=20, field_name="measurements.CTR",
            original_value=82.5, proposed_value=79.1,
            reason="复核原始仪器导出数据后更正录入值",
            evidence_reference="ATE-RAW-2026-009",
            requested_by=1, reviewed_by=2,
            reviewed_at=datetime(2026, 12, 6, 8, tzinfo=timezone.utc),
            review_notes="已核对原始导出文件及样品编号",
            approved_by=3,
            approved_at=datetime(2026, 12, 6, 9, tzinfo=timezone.utc),
            approval_notes="证据充分，批准更正",
            nonconformity_id=44,
            impact_assessment_status="pending_assessment",
        )
        details = _reliability_correction_approval_audit_details(correction)
        self.assertEqual(details["original_value"], 82.5)
        self.assertEqual(details["proposed_value"], 79.1)
        self.assertEqual(details["reason"], correction.reason)
        self.assertEqual(details["evidence_reference"], correction.evidence_reference)
        self.assertEqual(details["requested_by"], 1)
        self.assertEqual(details["reviewed_by"], 2)
        self.assertEqual(details["review_notes"], correction.review_notes)
        self.assertEqual(details["approved_by"], 3)
        self.assertEqual(details["approval_notes"], correction.approval_notes)
        self.assertEqual(details["nonconformity_id"], 44)
        self.assertEqual(details["impact_assessment_status"], "pending_assessment")

    def test_correction_rejects_snapshot_original_value_mismatch(self):
        original = SimpleNamespace(id=20, report_code="REL-020-RPT", version=1)
        source = {"observations": [{"id": 12, "result": "pass", "measurements": {}}]}
        correction = SimpleNamespace(
            id=32, observation_id=12, field_name="result",
            original_value="fail", proposed_value="pass",
            reason="复核原始记录确认判定录入错误",
            evidence_reference="RAW-002", requested_by=1, reviewed_by=2, approved_by=3,
        )
        with self.assertRaises(HTTPException) as context:
            _apply_approved_reliability_corrections(
                source, [correction], original, "修订判定值",
                datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
        self.assertEqual(context.exception.status_code, 409)


    def test_tampered_reliability_report_snapshot_is_rejected(self):
        report = SimpleNamespace(status="approved", content={"observations": []}, snapshot_sha256="0" * 64)
        with self.assertRaises(HTTPException) as context:
            _build_reliability_report_pdf(report)
        self.assertEqual(context.exception.status_code, 409)

    def test_replacement_delivery_must_preserve_original_customer_contact_and_channel(self):
        args = dict(
            original_channel="email", original_recipient_name="Customer QA",
            original_recipient_email="QA@example.com",
            replacement_channel="email", replacement_recipient_name="customer qa",
            replacement_recipient_email="qa@example.com",
        )
        _validate_reliability_replacement_delivery(**args)
        for changes in (
            {"replacement_channel": "portal"},
            {"replacement_recipient_name": "Another Customer"},
            {"replacement_recipient_email": "other@example.com"},
            {"replacement_recipient_email": None},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(HTTPException) as context:
                    _validate_reliability_replacement_delivery(**{**args, **changes})
                self.assertEqual(context.exception.status_code, 422)

        _validate_reliability_replacement_delivery(
            original_channel="portal", original_recipient_name="Customer QA",
            original_recipient_email=None, replacement_channel="portal",
            replacement_recipient_name="Customer QA", replacement_recipient_email=None,
        )

    def test_reliability_report_delivery_requires_email_for_email_channel(self):
        with self.assertRaises(ValueError):
            ReliabilityReportDeliveryCreate(channel="email", recipient_name="客户质量部", evidence_reference="MAIL-001")

    def test_reliability_report_delivery_requires_supported_channel_and_evidence(self):
        with self.assertRaises(ValueError):
            ReliabilityReportDeliveryCreate(channel="wechat", recipient_name="客户质量部", evidence_reference="DEL-001")
        with self.assertRaises(ValueError):
            ReliabilityReportDeliveryCreate(channel="portal", recipient_name="客户质量部", evidence_reference=" ")

    def test_reliability_report_delivery_normalizes_channel_and_text(self):
        payload = ReliabilityReportDeliveryCreate(channel=" PORTAL ", recipient_name=" 客户质量部 ", evidence_reference=" PORTAL-ACK-001 ")
        self.assertEqual(payload.channel, "portal")
        self.assertEqual(payload.recipient_name, "客户质量部")
        self.assertEqual(payload.evidence_reference, "PORTAL-ACK-001")



    def test_supersession_notice_requires_traceable_notification_evidence(self):
        payload = ReliabilityReportNoticeNotification(evidence_reference="MAIL-ACK-2026-001", notes="已发送旧版作废通知")
        self.assertEqual(payload.evidence_reference, "MAIL-ACK-2026-001")
        with self.assertRaises(ValueError):
            ReliabilityReportNoticeNotification(evidence_reference="  ")

    def test_supersession_notice_customer_acknowledgement_requires_evidence(self):
        payload = ReliabilityReportNoticeAcknowledgement(acknowledgement_reference="CUSTOMER-REPLY-001")
        self.assertEqual(payload.acknowledgement_reference, "CUSTOMER-REPLY-001")
        with self.assertRaises(ValueError):
            ReliabilityReportNoticeAcknowledgement(acknowledgement_reference="x")


    def test_measurements_reject_non_finite_values(self):
        with self.assertRaises(ValueError):
            _finite_tree({"CTR": float("nan")})

    def test_result_and_measurement_corrections_require_impact_assessment(self):
        self.assertEqual(_initial_correction_impact_status("result"), "pending_assessment")
        self.assertEqual(_initial_correction_impact_status("measurements.CTR"), "pending_assessment")
        self.assertEqual(_initial_correction_impact_status("notes"), "not_required")

    def test_impact_assessment_decisions_must_match_existing_nc_linkage(self):
        _validate_correction_impact_decision(decision="no_additional_nc", has_nonconformity=False)
        _validate_correction_impact_decision(decision="existing_nc_sufficient", has_nonconformity=True)
        _validate_correction_impact_decision(decision="follow_up_required", has_nonconformity=True)
        _validate_correction_impact_decision(decision="new_nc_required", has_nonconformity=False)
        for decision, linked in [
            ("no_additional_nc", True),
            ("existing_nc_sufficient", False),
            ("follow_up_required", False),
            ("new_nc_required", True),
        ]:
            with self.assertRaises(HTTPException):
                _validate_correction_impact_decision(decision=decision, has_nonconformity=linked)

    def test_impact_assessment_requires_notes_and_traceable_evidence(self):
        payload = ReliabilityCorrectionImpactAssessment(
            decision="existing_nc_sufficient",
            notes="现有不符合项已覆盖该观察记录的调查与纠正措施",
            evidence_reference="NC-INVESTIGATION-2026-021",
        )
        self.assertEqual(payload.decision, "existing_nc_sufficient")
        with self.assertRaises(ValueError):
            ReliabilityCorrectionImpactAssessment(
                decision="no_additional_nc", notes="无",
                evidence_reference="EV-001",
            )

    def test_reliability_nc_cannot_close_with_pending_correction_impact_review(self):
        for status in ("awaiting_approval", "pending_assessment"):
            with self.assertRaises(HTTPException) as context:
                _validate_reliability_correction_nc_closure([status])
            self.assertEqual(context.exception.status_code, 409)

    def test_reliability_nc_can_close_after_correction_impact_review_is_recorded(self):
        _validate_reliability_correction_nc_closure([])
        _validate_reliability_correction_nc_closure(["assessed_no_additional_nc"])
        _validate_reliability_correction_nc_closure(["assessed_existing_nc"])
        # follow_up_required is an assessed outcome; the linked NC/CAPA workflow
        # must still complete its own independent effectiveness verification.
        _validate_reliability_correction_nc_closure(["follow_up_required"])


    def test_failed_reliability_observations_require_linked_quality_nonconformities(self):
        observations = [
            SimpleNamespace(id=11, result="pass"),
            SimpleNamespace(id=12, result="fail"),
            SimpleNamespace(id=13, result="fail"),
        ]
        _validate_reliability_failure_nc_coverage(observations, {12, 13})
        with self.assertRaises(HTTPException) as missing:
            _validate_reliability_failure_nc_coverage(observations, {12})
        self.assertEqual(missing.exception.status_code, 409)
        self.assertIn("13", str(missing.exception.detail))

    def test_pass_only_reliability_study_does_not_require_nonconformities(self):
        _validate_reliability_failure_nc_coverage(
            [SimpleNamespace(id=21, result="pass")], set()
        )

    def test_failure_nonconformity_coverage_rejects_invalid_link_ids(self):
        with self.assertRaises(HTTPException) as invalid:
            _validate_reliability_failure_nc_coverage(
                [SimpleNamespace(id=31, result="fail")], {True}
            )
        self.assertEqual(invalid.exception.status_code, 409)

    def test_reliability_study_quantity_must_meet_approved_specification(self):
        _validate_reliability_specimen_quantity(20, 10, 8)
        _validate_reliability_specimen_quantity(20, 8, 8)
        with self.assertRaises(HTTPException) as below_requirement:
            _validate_reliability_specimen_quantity(20, 7, 8)
        self.assertEqual(below_requirement.exception.status_code, 409)

    def test_reliability_study_quantity_cannot_exceed_received_or_be_negative_requirement(self):
        with self.assertRaises(HTTPException):
            _validate_reliability_specimen_quantity(5, 6, 3)
        with self.assertRaises(HTTPException):
            _validate_reliability_specimen_quantity(10, 5, -1)


if __name__ == "__main__":
    unittest.main()



class ReliabilityTimepointNormalizationTests(unittest.TestCase):
    def test_near_equal_submitted_timepoint_normalizes_to_exact_plan_value(self):
        planned = [0.0, 24.0, 168.0, 500.0]
        self.assertEqual(_match_planned_reliability_timepoint(planned, 24.0000005), 24.0)
        self.assertEqual(_match_planned_reliability_timepoint(planned, 167.9999995), 168.0)

    def test_unplanned_or_out_of_tolerance_timepoint_is_rejected(self):
        planned = [0.0, 24.0, 168.0]
        self.assertIsNone(_match_planned_reliability_timepoint(planned, 24.000002))
        self.assertIsNone(_match_planned_reliability_timepoint(planned, 72.0))


class ReliabilityDispositionGateTests(unittest.IsolatedAsyncioTestCase):
    async def test_whole_sample_disposition_blocks_whole_sample_reliability(self):
        class FakeDB:
            async def scalar(self, query):
                return 123

        with self.assertRaises(HTTPException) as context:
            await _ensure_no_open_sample_disposition(FakeDB(), 1, None)
        self.assertEqual(context.exception.status_code, 409)

    async def test_no_open_disposition_allows_reliability(self):
        class FakeDB:
            async def scalar(self, query):
                return None

        await _ensure_no_open_sample_disposition(FakeDB(), 1, 7)


class OrdinaryTaskReliabilityGateTests(unittest.TestCase):
    def test_open_ordinary_test_tasks_block_reliability_studies(self):
        _validate_no_open_ordinary_test_tasks(0)
        with self.assertRaises(HTTPException) as context:
            _validate_no_open_ordinary_test_tasks(1)
        self.assertEqual(context.exception.status_code, 409)

    def test_invalid_ordinary_task_count_is_rejected(self):
        with self.assertRaises(HTTPException) as context:
            _validate_no_open_ordinary_test_tasks(-1)
        self.assertEqual(context.exception.status_code, 409)


class ReliabilityImportCommitAuditTests(unittest.TestCase):
    def test_commit_audit_captures_exact_observation_and_source_provenance(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        committed_at = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
        batch = SimpleNamespace(
            original_filename="ATE_export.csv", file_format="csv", file_size=4096,
            sha256="a" * 64, row_count=2, valid_count=2, invalid_count=0,
        )
        study = SimpleNamespace(id=17, study_number="REL-2026-001")
        observations = [
            SimpleNamespace(
                id=101, source_file_row=2, unit_identifier="U001", result="pass",
                measurement_time_basis="source_export",
            ),
            SimpleNamespace(
                id=102, source_file_row=3, unit_identifier="U002", result="fail",
                measurement_time_basis="import_time_fallback",
            ),
        ]

        details = _reliability_import_commit_audit_details(
            batch, study, observations, actor_id=9, committed_at=committed_at,
        )

        self.assertEqual(details["observation_ids"], [101, 102])
        self.assertEqual(details["source_file_rows"], [2, 3])
        self.assertEqual(details["failed_observation_ids"], [102])
        self.assertEqual(details["unit_count"], 2)
        self.assertEqual(details["source_export_timestamp_count"], 1)
        self.assertEqual(details["import_time_fallback_count"], 1)
        self.assertEqual(details["sha256"], "a" * 64)
        self.assertEqual(details["committed_by"], 9)
        self.assertEqual(details["committed_at"], committed_at.isoformat())


class ReliabilityImportPreviewIntegrityTests(unittest.TestCase):
    def test_source_download_header_preserves_utf8_filename_safely(self):
        header = _reliability_attachment_content_disposition("光耦可靠性测试.csv")
        self.assertEqual(
            header,
            'attachment; filename="reliability-export.csv"; filename*=UTF-8\'\'%E5%85%89%E8%80%A6%E5%8F%AF%E9%9D%A0%E6%80%A7%E6%B5%8B%E8%AF%95.csv',
        )
        self.assertNotIn(chr(13), header)
        self.assertNotIn(chr(10), header)
        self.assertEqual(
            _reliability_attachment_content_disposition('../../evil' + chr(13) + chr(10) + '".csv'),
            'attachment; filename="reliability-export.csv"; filename*=UTF-8\'\'evil_.csv',
        )

    def _batch(self):
        import hashlib
        from app.api.laboratory_reliability import _read_export_file

        raw = b"unit_identifier,observation_time_hours,result\nU001,24.0000005,PASS\n"
        headers, rows = _read_export_file("reliability.csv", raw)
        parsed = _parse_reliability_rows(headers, rows, {})
        parsed[0]["observation_time_hours"] = 24.0
        batch = SimpleNamespace(
            raw_file_data=raw, file_size=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
            original_filename="reliability.csv", source_headers=headers,
            column_mapping={}, parsed_rows=parsed, row_count=1,
            valid_count=1, invalid_count=0,
        )
        return batch

    def test_preview_data_must_match_reparsed_original_file(self):
        batch = self._batch()
        _validate_reliability_import_preview_integrity(batch, [0.0, 24.0])

    def test_empty_reliability_export_cannot_be_committed_as_a_successful_batch(self):
        import hashlib
        raw = b"unit_identifier,observation_time_hours,result\n"
        headers = ["unit_identifier", "observation_time_hours", "result"]
        batch = SimpleNamespace(
            raw_file_data=raw, file_size=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
            original_filename="reliability.csv", source_headers=headers,
            column_mapping={}, parsed_rows=[], row_count=0,
            valid_count=0, invalid_count=0,
        )
        with self.assertRaises(HTTPException) as context:
            _validate_reliability_import_preview_integrity(batch, [0.0, 24.0])
        self.assertEqual(context.exception.status_code, 409)

    def test_modified_preview_measurement_is_rejected(self):
        batch = self._batch()
        batch.parsed_rows[0]["result"] = "fail"
        with self.assertRaises(HTTPException) as context:
            _validate_reliability_import_preview_integrity(batch, [0.0, 24.0])
        self.assertEqual(context.exception.status_code, 409)

    def test_modified_original_file_is_rejected(self):
        batch = self._batch()
        batch.raw_file_data += b" "
        with self.assertRaises(HTTPException) as context:
            _validate_reliability_import_preview_integrity(batch, [0.0, 24.0])
        self.assertEqual(context.exception.status_code, 409)


    def test_preview_row_error_state_must_match_batch_counters(self):
        batch = self._batch()
        batch.parsed_rows[0]["errors"] = ["人为添加的预览错误"]
        with self.assertRaises(HTTPException) as context:
            _validate_reliability_import_preview_integrity(batch, [0.0, 24.0])
        self.assertEqual(context.exception.status_code, 409)

    def test_parser_errors_cannot_be_removed_from_persisted_preview(self):
        import hashlib
        from app.api.laboratory_reliability import _read_export_file

        raw = b"unit_identifier,observation_time_hours,result\nU001,not-a-number,PASS\n"
        headers, rows = _read_export_file("reliability.csv", raw)
        parsed = _parse_reliability_rows(headers, rows, {})
        self.assertTrue(parsed[0]["errors"])
        batch = SimpleNamespace(
            raw_file_data=raw, file_size=len(raw), sha256=hashlib.sha256(raw).hexdigest(),
            original_filename="reliability.csv", source_headers=headers,
            column_mapping={}, parsed_rows=parsed, row_count=1,
            valid_count=1, invalid_count=0,
        )

        # Simulate tampering that clears a parser error and adjusts the counters
        # so the old validator would have treated this row as valid.
        batch.parsed_rows[0]["errors"] = []
        with self.assertRaises(HTTPException) as context:
            _validate_reliability_import_preview_integrity(batch, [0.0, 24.0])
        self.assertEqual(context.exception.status_code, 409)

    def test_tampered_batch_counters_are_rejected(self):
        batch = self._batch()
        batch.valid_count = 0
        batch.invalid_count = 1
        with self.assertRaises(HTTPException) as context:
            _validate_reliability_import_preview_integrity(batch, [0.0, 24.0])
        self.assertEqual(context.exception.status_code, 409)

    def test_missing_or_malformed_row_errors_are_rejected(self):
        for errors in (None, "not-a-list", [None], [""]):
            batch = self._batch()
            batch.parsed_rows[0]["errors"] = errors
            with self.subTest(errors=errors):
                with self.assertRaises(HTTPException) as context:
                    _validate_reliability_import_preview_integrity(batch, [0.0, 24.0])
                self.assertEqual(context.exception.status_code, 409)



class ReliabilityImportDuplicateNormalizationTests(unittest.TestCase):
    def test_duplicate_source_headers_are_rejected(self):
        with self.assertRaises(HTTPException) as context:
            _parse_reliability_rows(
                ["Unit ID", "Observation Hours", "Result", " unit_id "],
                [["U001", 24, "PASS", "U002"]],
                {"unit_identifier": "Unit ID", "observation_time_hours": "Observation Hours", "result": "Result"},
            )
        self.assertEqual(context.exception.status_code, 422)

    def test_blank_source_headers_are_rejected(self):
        with self.assertRaises(HTTPException) as context:
            _parse_reliability_rows(
                ["Unit ID", "", "Result"],
                [["U001", 24, "PASS"]],
                {"unit_identifier": "Unit ID", "observation_time_hours": "Hours", "result": "Result"},
            )
        self.assertEqual(context.exception.status_code, 422)

    def test_duplicate_column_mapping_is_rejected(self):
        with self.assertRaises(HTTPException) as context:
            _parse_reliability_rows(
                ["Unit ID", "Observation Hours", "Result"],
                [["U001", 24, "PASS"]],
                {"unit_identifier": "Unit ID", "observation_time_hours": "Unit ID", "result": "Result"},
            )
        self.assertEqual(context.exception.status_code, 422)

    def test_boolean_observation_timepoint_is_rejected(self):
        rows = _parse_reliability_rows(
            ["Unit", "Hours", "Result"],
            [["U001", True, "PASS"]],
            {"unit_identifier": "Unit", "observation_time_hours": "Hours", "result": "Result"},
        )
        self.assertTrue(rows[0]["errors"])
        self.assertIn("不能使用布尔值", rows[0]["errors"][0])

    def test_near_equal_times_in_same_batch_are_rejected_after_normalization(self):
        rows = [
            {"unit_identifier": "U001", "observation_time_hours": 24.0},
            {"unit_identifier": "U001", "observation_time_hours": 24.0000005},
        ]
        with self.assertRaises(HTTPException) as context:
            _normalize_and_validate_reliability_import_rows(rows, [0.0, 24.0], set())
        self.assertEqual(context.exception.status_code, 409)
        self.assertEqual(rows[0]["observation_time_hours"], 24.0)
        self.assertEqual(rows[1]["observation_time_hours"], 24.0)

    def test_near_equal_time_cannot_duplicate_existing_observation(self):
        rows = [{"unit_identifier": "U001", "observation_time_hours": 24.0000005}]
        with self.assertRaises(HTTPException) as context:
            _normalize_and_validate_reliability_import_rows(rows, [0.0, 24.0], {("U001", 24.0)})
        self.assertEqual(context.exception.status_code, 409)

    def test_distinct_planned_timepoints_are_kept(self):
        rows = [
            {"unit_identifier": "U001", "observation_time_hours": 24.0000005},
            {"unit_identifier": "U001", "observation_time_hours": 168.0},
        ]
        _normalize_and_validate_reliability_import_rows(rows, [0.0, 24.0, 168.0], set())
        self.assertEqual([row["observation_time_hours"] for row in rows], [24.0, 168.0])




class ReliabilityDeliveryPdfArchiveTests(unittest.TestCase):
    def test_delivery_pdf_archive_is_bound_to_exact_report_delivery_and_hashes(self):
        import hashlib

        pdf = b"%PDF-1.7 immutable issued reliability report"
        pdf_digest = hashlib.sha256(pdf).hexdigest()
        report = SimpleNamespace(id=12)
        delivery = SimpleNamespace(id=34)
        artifact = SimpleNamespace(
            report_id=12, delivery_id=34,
            snapshot_sha256="a" * 64, pdf_sha256=pdf_digest,
            pdf_content=pdf,
        )
        self.assertEqual(
            _verify_reliability_delivery_artifact(
                artifact, report, delivery, "a" * 64
            ),
            pdf_digest,
        )
        for field, value in [
            ("report_id", 99),
            ("delivery_id", 99),
            ("snapshot_sha256", "b" * 64),
            ("pdf_sha256", "c" * 64),
        ]:
            tampered = SimpleNamespace(**vars(artifact))
            setattr(tampered, field, value)
            with self.subTest(field=field):
                with self.assertRaises(HTTPException) as context:
                    _verify_reliability_delivery_artifact(
                        tampered, report, delivery, "a" * 64
                    )
                self.assertEqual(context.exception.status_code, 409)

    def test_delivery_pdf_archive_model_enforces_one_artifact_per_delivery(self):
        from app.models.laboratory_reliability import LaboratoryReliabilityReportArtifact

        from sqlalchemy import UniqueConstraint

        constraints = LaboratoryReliabilityReportArtifact.__table__.constraints
        unique_columns = {
            tuple(column.name for column in constraint.columns)
            for constraint in constraints
            if isinstance(constraint, UniqueConstraint)
        }
        self.assertIn(("delivery_id",), unique_columns)

    def test_notice_model_prevents_reusing_one_replacement_delivery(self):
        from app.models.laboratory_reliability import LaboratoryReliabilityReportNotice
        from sqlalchemy import UniqueConstraint

        constraints = LaboratoryReliabilityReportNotice.__table__.constraints
        unique_columns = {
            tuple(column.name for column in constraint.columns)
            for constraint in constraints
            if isinstance(constraint, UniqueConstraint)
        }
        self.assertIn(("original_delivery_id",), unique_columns)
        self.assertIn(("replacement_delivery_id",), unique_columns)

    def test_notice_lifecycle_requires_state_consistent_audit_evidence(self):
        from app.api.laboratory_reliability import _validate_reliability_notice_state

        base = dict(
            notified_at=None, notification_evidence_reference=None, notified_by=None,
            acknowledged_at=None, acknowledgement_reference=None, acknowledged_by=None,
            replacement_delivery_id=None,
        )
        _validate_reliability_notice_state(SimpleNamespace(status="pending_notification", **base))
        notified = {
            **base, "notified_at": datetime(2026, 12, 4, tzinfo=timezone.utc),
            "notification_evidence_reference": "MAIL-001", "notified_by": 7,
        }
        _validate_reliability_notice_state(SimpleNamespace(status="notified", **notified))
        acknowledged = {
            **notified, "acknowledged_at": datetime(2026, 12, 4, tzinfo=timezone.utc),
            "acknowledgement_reference": "REPLY-001", "acknowledged_by": 8,
        }
        _validate_reliability_notice_state(SimpleNamespace(status="acknowledged", **acknowledged))
        invalid_states = [
            ("pending_notification", {**notified}),
            ("pending_notification", {**base, "replacement_delivery_id": 42}),
            ("notified", {**base}),
            ("notified", {**notified, "acknowledged_at": datetime(2026, 12, 4, tzinfo=timezone.utc)}),
            ("acknowledged", {**notified}),
            ("unknown", {**base}),
        ]
        for status, fields in invalid_states:
            with self.subTest(status=status, fields=fields):
                with self.assertRaises(HTTPException) as context:
                    _validate_reliability_notice_state(SimpleNamespace(status=status, **fields))
                self.assertEqual(context.exception.status_code, 409)

    def test_notice_linkage_rejects_crossed_report_delivery_and_recipient(self):
        original = SimpleNamespace(
            id=1, status="superseded", report_code="R-001", study_id=5,
            version=1, snapshot_sha256="a" * 64,
        )
        replacement = SimpleNamespace(
            id=2, status="approved", report_code="R-001", study_id=5,
            version=2, supersedes_report_id=1,
            content={"revision": {
                "report_id": 1, "report_code": "R-001", "version": 1,
                "previous_snapshot_sha256": "a" * 64,
            }},
        )
        original_delivery = SimpleNamespace(
            id=3, report_id=1, channel="email",
            recipient_name="Customer A", recipient_email="a@example.com",
        )
        notice = SimpleNamespace(
            original_report_id=1, replacement_report_id=2,
            original_delivery_id=3, channel="email",
            recipient_name="Customer A", recipient_email="a@example.com",
            status="pending_notification", notified_at=None,
            notification_evidence_reference=None, notified_by=None,
            acknowledged_at=None, acknowledgement_reference=None,
            acknowledged_by=None, replacement_delivery_id=None,
        )
        _validate_reliability_notice_linkage(
            notice, original, replacement, original_delivery
        )
        for field, value in [
            ("original_delivery_id", 99),
            ("replacement_report_id", 99),
            ("recipient_email", "other@example.com"),
            ("recipient_name", "Customer B"),
        ]:
            tampered = SimpleNamespace(**vars(notice))
            setattr(tampered, field, value)
            with self.subTest(field=field):
                with self.assertRaises(HTTPException) as context:
                    _validate_reliability_notice_linkage(
                        tampered, original, replacement, original_delivery
                    )
                self.assertEqual(context.exception.status_code, 409)

    def test_notice_linkage_rechecks_replacement_delivery_ownership(self):
        original = SimpleNamespace(
            id=1, status="superseded", report_code="R-001", study_id=5,
            version=1, snapshot_sha256="a" * 64,
        )
        replacement = SimpleNamespace(
            id=2, status="approved", report_code="R-001", study_id=5,
            version=2, supersedes_report_id=1,
            content={"revision": {
                "report_id": 1, "report_code": "R-001", "version": 1,
                "previous_snapshot_sha256": "a" * 64,
            }},
        )
        original_delivery = SimpleNamespace(
            id=3, report_id=1, channel="email",
            recipient_name="Customer A", recipient_email="a@example.com",
        )
        notice = SimpleNamespace(
            original_report_id=1, replacement_report_id=2,
            original_delivery_id=3, channel="email",
            recipient_name="Customer A", recipient_email="a@example.com",
            status="notified", notified_at=datetime(2026, 12, 5, tzinfo=timezone.utc),
            notification_evidence_reference="MAIL-001", notified_by=7,
            acknowledged_at=None, acknowledgement_reference=None,
            acknowledged_by=None, replacement_delivery_id=4,
        )
        valid_delivery = SimpleNamespace(
            id=4, report_id=2, channel="email",
            recipient_name="Customer A", recipient_email="a@example.com",
        )
        _validate_reliability_notice_linkage(
            notice, original, replacement, original_delivery, valid_delivery
        )
        for crossed in (
            SimpleNamespace(
                id=4, report_id=2, channel="postal",
                recipient_name="Customer A", recipient_email="a@example.com",
            ),
            SimpleNamespace(
                id=4, report_id=2, channel="email",
                recipient_name="Customer B", recipient_email="a@example.com",
            ),
            SimpleNamespace(
                id=4, report_id=2, channel="email",
                recipient_name="Customer A", recipient_email="other@example.com",
            ),
        ):
            with self.subTest(delivery=crossed):
                with self.assertRaises(HTTPException) as context:
                    _validate_reliability_notice_linkage(
                        notice, original, replacement, original_delivery, crossed
                    )
                self.assertEqual(context.exception.status_code, 409)
        with self.assertRaises(HTTPException) as crossed_report:
            _validate_reliability_notice_linkage(
                notice, original, replacement, original_delivery,
                SimpleNamespace(id=4, report_id=1),
            )
        self.assertEqual(crossed_report.exception.status_code, 409)
        with self.assertRaises(HTTPException) as missing_delivery:
            _validate_reliability_notice_linkage(
                notice, original, replacement, original_delivery
            )
        self.assertEqual(missing_delivery.exception.status_code, 409)


class ReliabilityReportRevisionConstraintTests(unittest.TestCase):
    def test_each_reliability_report_can_have_only_one_successor(self):
        from app.models.laboratory_reliability import LaboratoryReliabilityReport
        from sqlalchemy import UniqueConstraint

        constraints = LaboratoryReliabilityReport.__table__.constraints
        unique_columns = {
            tuple(column.name for column in constraint.columns)
            for constraint in constraints
            if isinstance(constraint, UniqueConstraint)
        }
        self.assertIn(("report_code", "version"), unique_columns)
        self.assertIn(("supersedes_report_id",), unique_columns)

    def test_customer_notice_is_unique_per_original_and_replacement_delivery(self):
        from sqlalchemy import UniqueConstraint
        from app.models.laboratory_reliability import LaboratoryReliabilityReportNotice

        constraints = LaboratoryReliabilityReportNotice.__table__.constraints
        unique_columns = {
            tuple(column.name for column in constraint.columns)
            for constraint in constraints
            if isinstance(constraint, UniqueConstraint)
        }
        self.assertIn(("original_delivery_id",), unique_columns)
        self.assertIn(("replacement_delivery_id",), unique_columns)


class ReliabilityDeliveryReportPairConstraintTests(unittest.TestCase):
    def test_artifact_and_notice_delivery_report_pairs_are_composite_foreign_keys(self):
        from sqlalchemy import ForeignKeyConstraint, UniqueConstraint
        from app.models.laboratory_reliability import (
            LaboratoryReliabilityReportArtifact,
            LaboratoryReliabilityReportDelivery,
            LaboratoryReliabilityReportNotice,
        )

        delivery_constraints = LaboratoryReliabilityReportDelivery.__table__.constraints
        delivery_unique_pairs = {
            tuple(column.name for column in constraint.columns)
            for constraint in delivery_constraints
            if isinstance(constraint, UniqueConstraint)
        }
        self.assertIn(("id", "report_id"), delivery_unique_pairs)

        expected = {
            "fk_lab_rel_artifact_delivery_report": (
                LaboratoryReliabilityReportArtifact.__table__,
                ("delivery_id", "report_id"),
            ),
            "fk_lab_rel_notice_original_delivery_report": (
                LaboratoryReliabilityReportNotice.__table__,
                ("original_delivery_id", "original_report_id"),
            ),
            "fk_lab_rel_notice_replacement_delivery_report": (
                LaboratoryReliabilityReportNotice.__table__,
                ("replacement_delivery_id", "replacement_report_id"),
            ),
        }
        for name, (table, columns) in expected.items():
            constraint = next(
                item for item in table.constraints
                if isinstance(item, ForeignKeyConstraint) and item.name == name
            )
            self.assertEqual(tuple(column.name for column in constraint.columns), columns)
            self.assertEqual(
                tuple(element.target_fullname for element in constraint.elements),
                (
                    "laboratory_reliability_report_deliveries.id",
                    "laboratory_reliability_report_deliveries.report_id",
                ),
            )


class ReliabilityStudyNumberConstraintTests(unittest.TestCase):
    def test_study_number_has_database_unique_constraint(self):
        from sqlalchemy import UniqueConstraint
        from app.models.laboratory_reliability import LaboratoryReliabilityStudy

        constraints = LaboratoryReliabilityStudy.__table__.constraints
        unique_columns = {
            tuple(column.name for column in constraint.columns)
            for constraint in constraints
            if isinstance(constraint, UniqueConstraint)
        }
        self.assertIn(("study_number",), unique_columns)



class ReliabilityFailureNonconformityCoverageTests(unittest.TestCase):
    def test_all_failed_observations_must_have_quality_nonconformity_links(self):
        observations = [
            SimpleNamespace(id=11, result="fail"),
            SimpleNamespace(id=12, result="pass"),
            SimpleNamespace(id=13, result="fail"),
        ]
        _validate_reliability_failure_nc_coverage(observations, {11, 13})

        with self.assertRaises(HTTPException) as missing:
            _validate_reliability_failure_nc_coverage(observations, {11})
        self.assertEqual(missing.exception.status_code, 409)
        self.assertIn("13", missing.exception.detail)

    def test_invalid_nonconformity_link_ids_are_rejected(self):
        observations = [SimpleNamespace(id=21, result="fail")]
        for invalid_ids in ({0}, {-1}, {True}, {"21"}):
            with self.subTest(invalid_ids=invalid_ids):
                with self.assertRaises(HTTPException) as context:
                    _validate_reliability_failure_nc_coverage(observations, invalid_ids)
                self.assertEqual(context.exception.status_code, 409)

    def test_existing_nonconformity_cannot_be_linked_across_customer_samples(self):
        with self.assertRaises(HTTPException) as wrong_sample:
            _validate_reliability_nonconformity_sample_link(
                nc_sample_id=901, study_sample_id=902, observation_id=41,
                linked_observation_id=None,
            )
        self.assertEqual(wrong_sample.exception.status_code, 409)

        with self.assertRaises(HTTPException) as wrong_observation:
            _validate_reliability_nonconformity_sample_link(
                nc_sample_id=902, study_sample_id=902, observation_id=41,
                linked_observation_id=42,
            )
        self.assertEqual(wrong_observation.exception.status_code, 409)

        _validate_reliability_nonconformity_sample_link(
            nc_sample_id=902, study_sample_id=902, observation_id=41,
            linked_observation_id=41,
        )
        _validate_reliability_nonconformity_sample_link(
            nc_sample_id=None, study_sample_id=902, observation_id=41,
            linked_observation_id=None,
        )

    def test_pass_observations_do_not_require_failure_nonconformities(self):
        observations = [SimpleNamespace(id=31, result="pass")]
        _validate_reliability_failure_nc_coverage(observations, set())


class ReliabilityCorrectionOrmGuardTests(unittest.TestCase):
    def _correction(self, status="pending_review", impact="awaiting_approval"):
        from app.models.laboratory_reliability import LaboratoryReliabilityObservationCorrection

        from sqlalchemy.orm.attributes import set_committed_value

        correction = LaboratoryReliabilityObservationCorrection(
            report_id=1, observation_id=2, field_name="result",
            original_value="pass", proposed_value="fail",
            reason="原始记录录入错误", evidence_reference="EVID-001",
            requested_by=10, status=status,
            impact_assessment_status=impact,
        )
        for attribute in inspect(correction).mapper.column_attrs:
            set_committed_value(correction, attribute.key, getattr(correction, attribute.key))
        return correction

    def test_correction_proposal_and_request_identity_are_immutable(self):
        from app.models.laboratory_reliability import _guard_reliability_correction_update

        for field, value in (
            ("proposed_value", "pass"),
            ("original_value", "fail"),
            ("reason", "改写后的理由"),
            ("evidence_reference", "OTHER"),
            ("requested_by", 99),
            ("observation_id", 99),
            ("report_id", 99),
        ):
            correction = self._correction()
            setattr(correction, field, value)
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    _guard_reliability_correction_update(None, None, correction)

    def test_review_requires_valid_transition_and_reviewer_provenance(self):
        from app.models.laboratory_reliability import _guard_reliability_correction_update

        correction = self._correction()
        correction.status = "reviewed"
        correction.reviewed_by = 20
        correction.reviewed_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        correction.review_notes = "技术审核通过"
        _guard_reliability_correction_update(None, None, correction)

        skipped = self._correction()
        skipped.status = "approved"
        skipped.approved_by = 30
        skipped.approved_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        skipped.impact_assessment_status = "pending_assessment"
        with self.assertRaises(ValueError):
            _guard_reliability_correction_update(None, None, skipped)

        incomplete = self._correction()
        incomplete.status = "reviewed"
        incomplete.review_notes = "缺少审核人和时间"
        with self.assertRaises(ValueError):
            _guard_reliability_correction_update(None, None, incomplete)

    def test_approval_requires_independent_approval_provenance(self):
        from app.models.laboratory_reliability import _guard_reliability_correction_update

        correction = self._correction(status="reviewed")
        correction.status = "approved"
        correction.approved_by = 30
        correction.approved_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        correction.approval_notes = "独立批准"
        correction.impact_assessment_status = "pending_assessment"
        _guard_reliability_correction_update(None, None, correction)

        incomplete = self._correction(status="reviewed")
        incomplete.status = "approved"
        incomplete.approved_by = 30
        incomplete.approval_notes = "缺少批准时间"
        incomplete.impact_assessment_status = "pending_assessment"
        with self.assertRaises(ValueError):
            _guard_reliability_correction_update(None, None, incomplete)

    def test_impact_assessment_is_one_time_and_requires_complete_evidence(self):
        from app.models.laboratory_reliability import _guard_reliability_correction_update

        correction = self._correction(status="approved", impact="pending_assessment")
        correction.impact_assessment_status = "assessed_existing_nc"
        correction.impact_assessment_decision = "existing_nc_sufficient"
        correction.impact_assessment_notes = "现有不符合项已覆盖风险"
        correction.impact_assessment_evidence_reference = "NC-001"
        correction.impact_assessed_by = 40
        correction.impact_assessed_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        correction.nonconformity_id = 55
        _guard_reliability_correction_update(None, None, correction)

        repeated = self._correction(status="approved", impact="assessed_existing_nc")
        repeated.impact_assessment_notes = "事后改写"
        with self.assertRaises(ValueError):
            _guard_reliability_correction_update(None, None, repeated)

    def test_correction_review_approval_and_impact_roles_must_be_independent(self):
        from app.models.laboratory_reliability import _guard_reliability_correction_update

        self_reviewed = self._correction()
        self_reviewed.status = "reviewed"
        self_reviewed.reviewed_by = self_reviewed.requested_by
        self_reviewed.reviewed_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "independent reviewer"):
            _guard_reliability_correction_update(None, None, self_reviewed)

        self_approved = self._correction(status="reviewed")
        self_approved.status = "approved"
        self_approved.approved_by = self_approved.requested_by
        self_approved.approved_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        self_approved.impact_assessment_status = "pending_assessment"
        with self.assertRaisesRegex(ValueError, "distinct approver"):
            _guard_reliability_correction_update(None, None, self_approved)

        reviewer_approved = self._correction(status="reviewed")
        reviewer_approved.reviewed_by = 20
        set_committed_value(reviewer_approved, "reviewed_by", 20)
        reviewer_approved.status = "approved"
        reviewer_approved.approved_by = 20
        reviewer_approved.approved_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        reviewer_approved.impact_assessment_status = "pending_assessment"
        with self.assertRaisesRegex(ValueError, "distinct approver"):
            _guard_reliability_correction_update(None, None, reviewer_approved)

        self_assessed = self._correction(status="approved", impact="pending_assessment")
        self_assessed.reviewed_by = 20
        self_assessed.approved_by = 30
        self_assessed.impact_assessment_status = "assessed_existing_nc"
        self_assessed.impact_assessment_decision = "existing_nc_sufficient"
        self_assessed.impact_assessment_notes = "现有不符合项已覆盖风险"
        self_assessed.impact_assessment_evidence_reference = "NC-001"
        self_assessed.impact_assessed_by = 30
        self_assessed.impact_assessed_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        for field in ("reviewed_by", "approved_by"):
            set_committed_value(self_assessed, field, getattr(self_assessed, field))
        with self.assertRaisesRegex(ValueError, "distinct assessor"):
            _guard_reliability_correction_update(None, None, self_assessed)

    def test_rejected_correction_cannot_be_reopened_or_deleted(self):
        from app.models.laboratory_reliability import (
            _block_reliability_correction_delete,
            _guard_reliability_correction_update,
        )

        correction = self._correction(status="rejected")
        correction.status = "pending_review"
        with self.assertRaises(ValueError):
            _guard_reliability_correction_update(None, None, correction)
        with self.assertRaises(ValueError):
            _block_reliability_correction_delete(None, None, correction)


class ReliabilityImportBatchOrmGuardTests(unittest.TestCase):
    def _batch(self):
        from app.models.laboratory_reliability import LaboratoryReliabilityImportBatch

        from sqlalchemy.orm.attributes import set_committed_value

        batch = LaboratoryReliabilityImportBatch(
            study_id=1, original_filename="stress.csv", file_format="csv",
            file_size=4, sha256="a" * 64, raw_file_data=b"data",
            source_headers=["unit", "result"], column_mapping={"unit": "unit_identifier"},
            parsed_rows=[{"unit_identifier": "U001", "result": "pass", "errors": []}],
            row_count=1, valid_count=1, invalid_count=0,
            status="previewed", imported_by=10,
        )
        for attribute in inspect(batch).mapper.column_attrs:
            set_committed_value(batch, attribute.key, getattr(batch, attribute.key))
        return batch

    def test_import_source_and_preview_cannot_be_rewritten(self):
        from app.models.laboratory_reliability import _guard_reliability_import_batch_update

        for field, value in (
            ("raw_file_data", b"evil"),
            ("sha256", "b" * 64),
            ("original_filename", "renamed.csv"),
            ("parsed_rows", [{"unit_identifier": "U999"}]),
            ("column_mapping", {"result": "unit_identifier"}),
            ("valid_count", 0),
        ):
            batch = self._batch()
            setattr(batch, field, value)
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    _guard_reliability_import_batch_update(None, None, batch)

    def test_preview_batch_can_be_committed_once_with_actor_and_timestamp(self):
        from app.models.laboratory_reliability import _guard_reliability_import_batch_update

        batch = self._batch()
        batch.status = "committed"
        batch.committed_by = 20
        batch.committed_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        _guard_reliability_import_batch_update(None, None, batch)

        from sqlalchemy.orm.attributes import set_committed_value

        repeated = self._batch()
        set_committed_value(repeated, "status", "committed")
        set_committed_value(repeated, "committed_by", 20)
        set_committed_value(repeated, "committed_at", datetime(2026, 12, 7, tzinfo=timezone.utc))
        repeated.status = "previewed"
        repeated.committed_by = None
        repeated.committed_at = None
        with self.assertRaises(ValueError):
            _guard_reliability_import_batch_update(None, None, repeated)

    def test_commit_requires_complete_provenance_and_delete_is_blocked(self):
        from app.models.laboratory_reliability import (
            _block_reliability_import_batch_delete,
            _guard_reliability_import_batch_update,
        )

        incomplete = self._batch()
        incomplete.status = "committed"
        incomplete.committed_by = 20
        with self.assertRaises(ValueError):
            _guard_reliability_import_batch_update(None, None, incomplete)
        with self.assertRaises(ValueError):
            _block_reliability_import_batch_delete(None, None, self._batch())


class ReliabilityNoticeOrmGuardTests(unittest.TestCase):
    def _notice(self, status="pending_notification"):
        notice = LaboratoryReliabilityReportNotice(
            id=41, original_report_id=11, replacement_report_id=12,
            original_delivery_id=31, replacement_delivery_id=None,
            recipient_name="Customer QA", recipient_email="qa@example.test",
            channel="email", status=status,
            notified_at=datetime(2026, 12, 6, tzinfo=timezone.utc) if status in {"notified", "acknowledged"} else None,
            notification_evidence_reference="NOTICE-41" if status in {"notified", "acknowledged"} else None,
            notification_notes="Replacement notice sent" if status in {"notified", "acknowledged"} else None,
            notified_by=6 if status in {"notified", "acknowledged"} else None,
            acknowledged_at=datetime(2026, 12, 7, tzinfo=timezone.utc) if status == "acknowledged" else None,
            acknowledgement_reference="ACK-41" if status == "acknowledged" else None,
            acknowledgement_notes="Customer confirmed receipt" if status == "acknowledged" else None,
            acknowledged_by=7 if status == "acknowledged" else None,
            created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        for column in notice.__table__.columns:
            set_committed_value(notice, column.key, getattr(notice, column.key))
        return notice

    def test_notice_notification_and_acknowledgement_are_one_way(self):
        notice = self._notice()
        notice.status = "notified"
        notice.notified_at = datetime(2026, 12, 6, tzinfo=timezone.utc)
        notice.notification_evidence_reference = "NOTICE-41"
        notice.notified_by = 6
        _guard_reliability_notice_update(None, None, notice)

        notice = self._notice("notified")
        notice.status = "acknowledged"
        notice.acknowledged_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        notice.acknowledgement_reference = "ACK-41"
        notice.acknowledged_by = 7
        _guard_reliability_notice_update(None, None, notice)

    def test_notice_identity_and_recorded_evidence_cannot_be_rewritten(self):
        notice = self._notice("notified")
        notice.recipient_email = "attacker@example.test"
        with self.assertRaisesRegex(ValueError, "identity is immutable"):
            _guard_reliability_notice_update(None, None, notice)

        notice = self._notice("notified")
        notice.notification_evidence_reference = "CHANGED"
        with self.assertRaisesRegex(ValueError, "only be recorded during"):
            _guard_reliability_notice_update(None, None, notice)

    def test_replacement_delivery_can_be_linked_once_after_notification(self):
        notice = self._notice("notified")
        notice.replacement_delivery_id = 32
        _guard_reliability_notice_update(None, None, notice)

        notice = self._notice("notified")
        set_committed_value(notice, "replacement_delivery_id", 32)
        notice.replacement_delivery_id = 33
        with self.assertRaisesRegex(ValueError, "linked once"):
            _guard_reliability_notice_update(None, None, notice)

    def test_notice_cannot_skip_lifecycle_or_be_deleted(self):
        notice = self._notice()
        notice.status = "acknowledged"
        notice.acknowledged_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        notice.acknowledgement_reference = "ACK-41"
        notice.acknowledged_by = 7
        with self.assertRaisesRegex(ValueError, "invalid lifecycle"):
            _guard_reliability_notice_update(None, None, notice)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_reliability_notice_delete(None, None, self._notice())


class ReliabilityNoticeAuditSnapshotTests(unittest.TestCase):
    def test_notice_audit_snapshot_preserves_both_report_versions_and_delivery_evidence(self):
        notified_at = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)
        acknowledged_at = datetime(2026, 12, 7, 10, 30, tzinfo=timezone.utc)
        original = SimpleNamespace(
            id=11, report_code="REL-2026-011", version=1,
            status="superseded", snapshot_sha256="a" * 64,
        )
        replacement = SimpleNamespace(
            id=12, report_code="REL-2026-011", version=2,
            status="approved", snapshot_sha256="b" * 64,
        )
        original_delivery = SimpleNamespace(
            id=31, report_id=11, channel="email",
            recipient_name="Customer QA", recipient_email="qa@example.test",
            evidence_reference="MAIL-OLD-31", delivered_by=4,
            delivered_at=datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc),
        )
        replacement_delivery = SimpleNamespace(
            id=32, report_id=12, channel="email",
            recipient_name="Customer QA", recipient_email="qa@example.test",
            evidence_reference="MAIL-NEW-32", delivered_by=5,
            delivered_at=datetime(2026, 12, 6, 9, 30, tzinfo=timezone.utc),
        )
        notice = SimpleNamespace(
            id=41, status="acknowledged", recipient_name="Customer QA",
            recipient_email="qa@example.test", channel="email",
            notified_at=notified_at, notification_evidence_reference="NOTICE-41",
            notification_notes="Replacement notice sent",
            notified_by=6, acknowledged_at=acknowledged_at,
            acknowledgement_reference="ACK-41",
            acknowledgement_notes="Customer confirmed receipt",
            acknowledged_by=7,
            created_at=datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc),
        )
        details = _reliability_notice_audit_details(
            notice, original, replacement, original_delivery, replacement_delivery,
        )
        self.assertEqual(details["original_report"]["snapshot_sha256"], "a" * 64)
        self.assertEqual(details["replacement_report"]["version"], 2)
        self.assertEqual(details["original_delivery"]["evidence_reference"], "MAIL-OLD-31")
        self.assertEqual(details["replacement_delivery"]["id"], 32)
        self.assertEqual(details["recipient_email"], "qa@example.test")
        self.assertEqual(details["notification_evidence_reference"], "NOTICE-41")
        self.assertEqual(details["acknowledgement_reference"], "ACK-41")
        self.assertEqual(details["notified_by"], 6)
        self.assertEqual(details["acknowledged_by"], 7)
        self.assertEqual(details["notified_at"], notified_at.isoformat())
        self.assertEqual(details["acknowledged_at"], acknowledged_at.isoformat())

    def test_notice_audit_snapshot_keeps_replacement_delivery_explicitly_absent(self):
        original = SimpleNamespace(
            id=11, report_code="REL-2026-011", version=1,
            status="superseded", snapshot_sha256="a" * 64,
        )
        replacement = SimpleNamespace(
            id=12, report_code="REL-2026-011", version=2,
            status="approved", snapshot_sha256="b" * 64,
        )
        original_delivery = SimpleNamespace(
            id=31, report_id=11, channel="email",
            recipient_name="Customer QA", recipient_email="qa@example.test",
            evidence_reference="MAIL-OLD-31", delivered_by=4,
            delivered_at=None,
        )
        notice = SimpleNamespace(
            id=41, status="notified", recipient_name="Customer QA",
            recipient_email="qa@example.test", channel="email",
            notified_at=None, notification_evidence_reference="NOTICE-41",
            notification_notes=None, notified_by=6, acknowledged_at=None,
            acknowledgement_reference=None, acknowledgement_notes=None,
            acknowledged_by=None, created_at=None,
        )
        details = _reliability_notice_audit_details(
            notice, original, replacement, original_delivery,
        )
        self.assertIsNone(details["replacement_delivery"])
        self.assertIsNone(details["acknowledgement_reference"])


def test_reliability_completion_rejects_existing_nc_for_another_customer_sample():
    from types import SimpleNamespace
    from app.api.laboratory_reliability import _validate_reliability_nonconformity_for_observation

    nc = SimpleNamespace(sample_id=902, laboratory_reliability_observation_id=41)
    study = SimpleNamespace(sample_id=901)
    observation = SimpleNamespace(id=41)
    with pytest.raises(HTTPException) as exc:
        _validate_reliability_nonconformity_for_observation(nc, study, observation)
    assert exc.value.status_code == 409


def test_reliability_completion_rejects_nc_linked_to_a_different_observation():
    from types import SimpleNamespace
    from app.api.laboratory_reliability import _validate_reliability_nonconformity_for_observation

    nc = SimpleNamespace(sample_id=901, laboratory_reliability_observation_id=42)
    study = SimpleNamespace(sample_id=901)
    observation = SimpleNamespace(id=41)
    with pytest.raises(HTTPException) as exc:
        _validate_reliability_nonconformity_for_observation(nc, study, observation)
    assert exc.value.status_code == 409


def test_reliability_completion_accepts_nc_linked_to_same_sample_and_observation():
    from types import SimpleNamespace
    from app.api.laboratory_reliability import _validate_reliability_nonconformity_for_observation

    nc = SimpleNamespace(sample_id=901, laboratory_reliability_observation_id=41)
    study = SimpleNamespace(sample_id=901)
    observation = SimpleNamespace(id=41)
    _validate_reliability_nonconformity_for_observation(nc, study, observation)

def test_reliability_correction_review_audit_preserves_rejected_proposal_snapshot():
    requested_at = datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)
    reviewed_at = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
    correction = SimpleNamespace(
        id=71, status="rejected", report_id=18, observation_id=44,
        field_name="result", original_value="fail", proposed_value="pass",
        reason="复核原始设备数据后提出更正", evidence_reference="RAW-SHA256-71",
        requested_by=2, requested_at=requested_at, reviewed_by=3,
        reviewed_at=reviewed_at, review_notes="证据不足，不接受本次更正",
    )
    details = _reliability_correction_review_audit_details(correction, "rejected")
    assert details["decision"] == "rejected"
    assert details["status"] == "rejected"
    assert details["report_id"] == 18
    assert details["observation_id"] == 44
    assert details["original_value"] == "fail"
    assert details["proposed_value"] == "pass"
    assert details["evidence_reference"] == "RAW-SHA256-71"
    assert details["requested_at"] == requested_at.isoformat()
    assert details["reviewed_at"] == reviewed_at.isoformat()
    assert details["review_notes"] == "证据不足，不接受本次更正"




def test_reliability_correction_review_audit_includes_report_sample_and_observation_source():
    correction = SimpleNamespace(
        id=82, status="reviewed", report_id=18, observation_id=44,
        field_name="result", original_value="pass", proposed_value="fail",
        reason="复核后提出更正", evidence_reference="RAW-82",
        requested_by=2, requested_at=datetime(2026, 12, 7, 8, tzinfo=timezone.utc),
        reviewed_by=3, reviewed_at=datetime(2026, 12, 7, 9, tzinfo=timezone.utc),
        review_notes="已核验原始记录",
    )
    report = SimpleNamespace(
        id=18, report_code="REL-018-RPT", version=3, study_id=11,
        snapshot_sha256="d" * 64,
        content={"study": {"sample_id": 901, "sample_code": "SMP-901"}},
    )
    source = {"id": 44, "unit_identifier": "U-044", "result": "pass"}
    details = _reliability_correction_review_audit_details(
        correction, "accepted", report=report, observation_snapshot=source,
    )
    assert details["report"]["version"] == 3
    assert details["report"]["snapshot_sha256"] == "d" * 64
    assert details["sample"] == {"sample_id": 901, "sample_code": "SMP-901"}
    assert details["source_observation"] == source


def test_reliability_correction_impact_audit_preserves_full_provenance_snapshot():
    assessed_at = datetime(2026, 12, 7, 10, 0, tzinfo=timezone.utc)
    correction = SimpleNamespace(
        id=72, impact_assessment_status="follow_up_required",
        field_name="result", original_value="pass", proposed_value="fail",
        reason="原始数据复核发现判定录入偏差", evidence_reference="RAW-72",
        requested_by=2, requested_at=assessed_at, reviewed_by=3,
        reviewed_at=assessed_at, approved_by=4, approved_at=assessed_at,
        nonconformity_id=91, impact_assessment_notes="需要后续跟进并验证纠正措施",
        impact_assessment_evidence_reference="IMPACT-72",
        impact_assessed_by=5, impact_assessed_at=assessed_at,
    )
    study = SimpleNamespace(id=11)
    report = SimpleNamespace(
        id=18, report_code="REL-018", version=3, snapshot_sha256="a" * 64,
    )
    observation = SimpleNamespace(
        id=44, study_id=11, unit_identifier="U-044",
        observation_time_hours=168, result="pass",
    )
    details = _reliability_correction_impact_audit_details(
        correction, study=study, report=report, observation=observation,
        previous_status="pending_assessment", decision="follow_up_required",
    )
    assert details["correction_id"] == 72
    assert details["previous_impact_assessment_status"] == "pending_assessment"
    assert details["impact_assessment_status"] == "follow_up_required"
    assert details["report"] == {
        "id": 18, "report_code": "REL-018", "version": 3, "snapshot_sha256": "a" * 64,
    }
    assert details["observation"]["id"] == 44
    assert details["observation"]["unit_identifier"] == "U-044"
    assert details["original_value"] == "pass"
    assert details["proposed_value"] == "fail"
    assert details["nonconformity_id"] == 91
    assert details["impact_assessment_evidence_reference"] == "IMPACT-72"
    assert details["impact_assessed_by"] == 5
    assert details["source_observation_unchanged"] is True


def test_reliability_report_revision_audit_preserves_version_and_correction_chain():
    predecessor = SimpleNamespace(
        id=18, report_code="REL-018-RPT", version=2, snapshot_sha256="a" * 64,
    )
    correction = {
        "correction_id": 72, "observation_id": 44, "field_name": "result",
        "original_value": "pass", "approved_value": "fail",
        "reason": "原始记录复核确认判定录入错误",
        "evidence_reference": "RAW-72",
        "impact_assessment_decision": "follow_up_required",
        "nonconformity_id": 91,
    }
    revised = SimpleNamespace(
        id=19, report_code="REL-018-RPT", version=3, study_id=11,
        snapshot_sha256="b" * 64,
        content={"revision": {
            "revision_scope": "controlled_data_correction",
            "observation_data_changed": True,
            "applied_correction_ids": [72],
        }, "applied_data_corrections": [correction]},
    )
    details = _reliability_report_revision_audit_details(
        predecessor, revised, "经批准的数据更正形成新版本",
    )
    assert details["predecessor_report_id"] == 18
    assert details["predecessor_version"] == 2
    assert details["predecessor_snapshot_sha256"] == "a" * 64
    assert details["revised_report_id"] == 19
    assert details["revised_version"] == 3
    assert details["revised_snapshot_sha256"] == "b" * 64
    assert details["revision_scope"] == "controlled_data_correction"
    assert details["observation_data_changed"] is True
    assert details["applied_correction_ids"] == [72]
    assert details["applied_data_corrections"][0]["nonconformity_id"] == 91

def test_reliability_correction_request_audit_preserves_source_and_sample_provenance():
    requested_at = datetime(2026, 12, 7, 11, 0, tzinfo=timezone.utc)
    correction = SimpleNamespace(
        id=81, status="pending_review", observation_id=44,
        field_name="result", original_value="pass", proposed_value="fail",
        reason="复核原始测试记录后提出更正", evidence_reference="RAW-81-SHA256",
        requested_by=7, requested_at=requested_at,
    )
    report = SimpleNamespace(
        id=18, report_code="REL-018-RPT", version=3, study_id=11,
        snapshot_sha256="c" * 64,
        content={"study": {"sample_id": 901, "sample_code": "SMP-901"}},
    )
    source = {"id": 44, "unit_identifier": "U-044", "observation_time_hours": 168, "result": "pass"}
    details = _reliability_correction_request_audit_details(
        correction, report=report, observation_snapshot=source,
    )
    assert details["report"] == {
        "id": 18, "report_code": "REL-018-RPT", "version": 3,
        "study_id": 11, "snapshot_sha256": "c" * 64,
    }
    assert details["study"] == {"id": 11, "sample_id": 901, "sample_code": "SMP-901"}
    assert details["source_observation"] == source
    assert details["original_value"] == "pass"
    assert details["proposed_value"] == "fail"
    assert details["reason"] == correction.reason
    assert details["evidence_reference"] == correction.evidence_reference
    assert details["requested_by"] == 7
    assert details["requested_at"] == requested_at.isoformat()

def test_reliability_correction_source_requires_exact_report_study_sample_and_observation():
    report = SimpleNamespace(
        study_id=11,
        content={"study": {"id": 11, "sample_id": 901}},
    )
    study = SimpleNamespace(id=11, sample_id=901)
    observation = SimpleNamespace(
        id=44, study_id=11, unit_identifier="U-044",
        observation_time_hours=168, result="pass",
        measurements={"CTR": 82.5}, notes="稳定",
    )
    snapshot = {
        "id": 44, "unit_identifier": "U-044", "observation_time_hours": 168,
        "result": "pass", "measurements": {"CTR": 82.5}, "notes": "稳定",
    }
    _validate_reliability_correction_source_snapshot(report, study, observation, snapshot)

    mismatched_sample = SimpleNamespace(id=11, sample_id=902)
    with pytest.raises(HTTPException) as exc:
        _validate_reliability_correction_source_snapshot(report, mismatched_sample, observation, snapshot)
    assert exc.value.status_code == 409

    mismatched_observation = dict(snapshot, result="fail")
    with pytest.raises(HTTPException) as exc:
        _validate_reliability_correction_source_snapshot(report, study, observation, mismatched_observation)
    assert exc.value.status_code == 409

    foreign_observation = SimpleNamespace(**{**observation.__dict__, "study_id": 12})
    with pytest.raises(HTTPException) as exc:
        _validate_reliability_correction_source_snapshot(report, study, foreign_observation, snapshot)
    assert exc.value.status_code == 409

def test_reliability_correction_rejects_stale_or_cross_linked_nonconformity():
    correction = SimpleNamespace(nonconformity_id=91)
    with pytest.raises(HTTPException) as exc:
        _validate_reliability_correction_nonconformity_link(correction, None)
    assert exc.value.status_code == 409

    wrong_nc = SimpleNamespace(id=92)
    with pytest.raises(HTTPException) as exc:
        _validate_reliability_correction_nonconformity_link(correction, wrong_nc)
    assert exc.value.status_code == 409

    matching_nc = SimpleNamespace(id=91)
    _validate_reliability_correction_nonconformity_link(correction, matching_nc)

    unlinked_correction = SimpleNamespace(nonconformity_id=None)
    _validate_reliability_correction_nonconformity_link(unlinked_correction, None)



def test_reliability_revision_link_requires_exact_approved_predecessor_snapshot():
    from types import SimpleNamespace
    from app.api.laboratory_reliability import _validate_reliability_revision_link

    predecessor = SimpleNamespace(
        id=18, report_code="REL-018-RPT", study_id=11, version=2,
        snapshot_sha256="a" * 64,
    )
    revised = SimpleNamespace(
        id=19, report_code="REL-018-RPT", study_id=11, version=3,
        supersedes_report_id=18,
        content={"revision": {
            "report_id": 18, "report_code": "REL-018-RPT", "version": 2,
            "previous_snapshot_sha256": "a" * 64,
        }},
    )
    _validate_reliability_revision_link(revised, predecessor)

    revised.content["revision"]["previous_snapshot_sha256"] = "b" * 64
    with pytest.raises(HTTPException) as exc:
        _validate_reliability_revision_link(revised, predecessor)
    assert exc.value.status_code == 409

    revised.content["revision"]["previous_snapshot_sha256"] = "a" * 64
    revised.supersedes_report_id = 17
    with pytest.raises(HTTPException) as exc:
        _validate_reliability_revision_link(revised, predecessor)
    assert exc.value.status_code == 409


def test_reliability_report_export_revalidates_predecessor_snapshot_and_status():
    import asyncio
    import hashlib
    from types import SimpleNamespace
    from app.api.laboratory_reliability import _validate_reliability_report_predecessor_snapshot

    import json

    predecessor_content = {
        "study": {"id": 11},
        "observations": [{
            "id": 1, "unit_identifier": "UNIT-001",
            "observation_time_hours": 24, "result": "pass",
            "measurement_time_basis": "recorded_at_import",
            "measurements": {},
        }],
        "events": [],
        "pass_count": 1,
        "fail_count": 0,
    }
    canonical = json.dumps(
        predecessor_content, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    predecessor = SimpleNamespace(
        id=18, report_code="REL-018-RPT", study_id=11, version=2,
        snapshot_sha256=hashlib.sha256(canonical).hexdigest(),
        content=predecessor_content, status="superseded",
    )
    revised = SimpleNamespace(
        id=19, report_code="REL-018-RPT", study_id=11, version=3,
        supersedes_report_id=18,
        content={"revision": {
            "report_id": 18, "report_code": "REL-018-RPT", "version": 2,
            "previous_snapshot_sha256": predecessor.snapshot_sha256,
        }},
    )

    class FakeDB:
        async def get(self, model, object_id):
            return predecessor if object_id == 18 else None

    asyncio.run(_validate_reliability_report_predecessor_snapshot(FakeDB(), revised))

    predecessor.status = "approved"
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_validate_reliability_report_predecessor_snapshot(FakeDB(), revised))
    assert exc.value.status_code == 409

    predecessor.status = "superseded"
    predecessor.snapshot_sha256 = "f" * 64
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_validate_reliability_report_predecessor_snapshot(FakeDB(), revised))
    assert exc.value.status_code == 409


def test_reliability_study_register_has_sample_filtered_paged_route():
    from app.api.laboratory_reliability import router

    route = next(
        route for route in router.routes
        if getattr(route, "path", None) == "/api/laboratory/reliability/studies/paged"
        and "GET" in getattr(route, "methods", set())
    )
    params = {parameter.name for parameter in route.dependant.query_params}
    assert {"sample_id", "limit", "offset"} <= params

class ReliabilityImportSourceDownloadAuditTests(unittest.TestCase):
    def test_download_audit_captures_source_identity_and_validation_counts(self):
        batch = SimpleNamespace(
            id=51, study_id=12, original_filename="ATE_2026-12-18.xlsx",
            file_format="xlsx", file_size=8192, sha256="a" * 64,
            row_count=24, valid_count=22, invalid_count=2, status="validated",
        )
        details = _reliability_import_source_download_audit_details(batch)
        self.assertEqual(details, {
            "study_id": 12,
            "original_filename": "ATE_2026-12-18.xlsx",
            "file_format": "xlsx",
            "file_size": 8192,
            "sha256": "a" * 64,
            "row_count": 24,
            "valid_count": 22,
            "invalid_count": 2,
            "status": "validated",
        })
