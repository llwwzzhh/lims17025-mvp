import unittest
import asyncio
import tempfile
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from datetime import datetime, timezone

from sqlalchemy.dialects import postgresql, sqlite

from fastapi import HTTPException

from app.models.core import EquipmentCalibrationImpactAssessment

from app.api.equipment import (
    _calibration_impact_query,
    _calibration_impact_usage_query,
    _locked_calibration_impact_usage_query,
    _calibration_impact_reliability_study_query,
    _locked_calibration_impact_reliability_study_query,
    _locked_calibration_impact_reliability_reports_query,
    _locked_calibration_impact_query,
    _locked_calibration_impact_reports_query,
    _locked_calibration_impact_assessment_query,
    _locked_calibration_report_action_query,
    _locked_calibration_retest_work_item_query,
    _locked_equipment_retest_sample_query,
    _lock_calibration_retest_sample,
    _lock_calibration_report_restriction_for_approval,
    _lock_calibration_report_restriction_for_release,
    _locked_calibration_report_restriction_query,
    _reports_referencing_test_records,
    _validate_impact_assessment_review,
    _validate_calibration_report_restriction_approval,
    _locked_report_restriction_delivery_query,
    _locked_report_restriction_notice_query,
    _locked_report_restriction_report_query,
    _validate_calibration_impact_snapshot,
    _calibration_impact_assessment_audit_details,
    _calibration_certificate_evidence_snapshot,
    _calibration_record_audit_details,
    _validate_calibration_impact_nc_link,
    _validate_calibration_report_action,
    _calibration_impact_report_action_integrity,
    _validate_replacement_report,
    _validate_report_action_customer_closure,
    _validate_calibration_report_revision_delivery_closure,
    _validate_calibration_report_recall_closure,
    _validate_calibration_retest_closure,
)


class EquipmentCalibrationImpactQueryTests(unittest.TestCase):

    def test_calibration_record_audit_snapshot_preserves_certificate_and_equipment_state(self):
        equipment = SimpleNamespace(
            id=7, equipment_code="EQ-007", name="Temperature chamber",
            status="out_of_service",
            calibration_due_at=datetime(2027, 1, 15, tzinfo=timezone.utc),
        )
        item = SimpleNamespace(
            id=18, certificate_number="CAL-2026-018",
            calibrated_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            valid_until=datetime(2027, 1, 15, tzinfo=timezone.utc),
            result="limited", certificate_reference="archive/cert-018.pdf",
            recorded_by=4,
        )
        snapshot = _calibration_record_audit_details(equipment=equipment, item=item)
        self.assertEqual(snapshot["equipment_id"], 7)
        self.assertEqual(snapshot["equipment_code"], "EQ-007")
        self.assertEqual(snapshot["calibration_id"], 18)
        self.assertEqual(snapshot["certificate_number"], "CAL-2026-018")
        self.assertEqual(snapshot["calibrated_at"], "2026-12-01T00:00:00+00:00")
        self.assertEqual(snapshot["valid_until"], "2027-01-15T00:00:00+00:00")
        self.assertEqual(snapshot["result"], "limited")
        self.assertEqual(snapshot["certificate_reference"], "archive/cert-018.pdf")
        self.assertEqual(snapshot["recorded_by"], 4)
        self.assertEqual(snapshot["equipment_status_after_recording"], "out_of_service")
        self.assertEqual(
            snapshot["equipment_calibration_due_at_after_recording"],
            "2027-01-15T00:00:00+00:00",
        )


    def test_impact_assessment_audit_captures_verified_certificate_metadata_separately_from_reference(self):
        item = SimpleNamespace(
            equipment_id=7, calibration_id=8,
            candidate_test_record_ids=[], candidate_usage_record_ids=[],
            candidate_task_ids=[], candidate_reliability_study_ids=[],
            affected_report_ids=[], affected_reliability_report_ids=[],
            assessment_rationale="Out of tolerance", evidence_reference="External register",
            status="pending", disposition=None, review_notes=None,
            created_by=3, reviewed_by=None, reviewed_at=None,
        )
        evidence = {
            "archive_status": "verified", "file_id": 99,
            "file_name": "calibration.pdf", "size_bytes": 1024,
            "sha256": "a" * 64,
        }
        details = _calibration_impact_assessment_audit_details(item, certificate_evidence=evidence)
        self.assertEqual(details["calibration_certificate_evidence"], evidence)
        self.assertEqual(details["evidence_reference"], "External register")

    def test_certificate_evidence_snapshot_verifies_file_integrity_and_reports_legacy_absence(self):
        class FakeDB:
            def __init__(self, archived):
                self.archived = archived

            async def scalar(self, statement):
                return self.archived

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "equipment-calibration"
            root.mkdir()
            content = b"%PDF-1.7\ncalibration certificate"
            (root / "certificate-key").write_bytes(content)
            archived = SimpleNamespace(
                id=99, calibration_id=8, storage_key="certificate-key",
                file_name="calibration.pdf", content_type="application/pdf",
                size_bytes=len(content),
                sha256=__import__("hashlib").sha256(content).hexdigest(),
                uploaded_by=4, uploaded_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
            )
            with patch("app.api.equipment.settings.attachment_storage_root", directory):
                snapshot = asyncio.run(_calibration_certificate_evidence_snapshot(
                    FakeDB(archived), calibration_id=8,
                ))
                self.assertEqual(snapshot["archive_status"], "verified")
                self.assertEqual(snapshot["file_id"], 99)
                self.assertEqual(snapshot["sha256"], archived.sha256)

                (root / "certificate-key").write_bytes(b"%PDF-tampered")
                with self.assertRaises(HTTPException) as tampered:
                    asyncio.run(_calibration_certificate_evidence_snapshot(
                        FakeDB(archived), calibration_id=8,
                    ))
                self.assertEqual(tampered.exception.status_code, 409)

                absent = asyncio.run(_calibration_certificate_evidence_snapshot(
                    FakeDB(None), calibration_id=8,
                ))
                self.assertEqual(absent["archive_status"], "not_archived")
                self.assertIsNone(absent["file_id"])

    def test_calibration_impact_assessment_audit_details_capture_scope_and_review(self):
        item = SimpleNamespace(
            equipment_id=7, calibration_id=8,
            candidate_test_record_ids=[11, 12],
            candidate_usage_record_ids=[21],
            candidate_task_ids=[31],
            candidate_reliability_study_ids=[41],
            affected_report_ids=[51],
            affected_reliability_report_ids=[61],
            assessment_rationale="Calibration result outside tolerance",
            evidence_reference="CERT-IMPACT-2026",
            status="reviewed", disposition="report_restriction",
            review_notes="Restrict affected reports pending customer notification",
            created_by=3, reviewed_by=4,
            reviewed_at=datetime(2026, 12, 6, 11, 0, tzinfo=timezone.utc),
        )
        details = _calibration_impact_assessment_audit_details(item)
        self.assertEqual(details["candidate_test_record_ids"], [11, 12])
        self.assertEqual(details["candidate_usage_record_ids"], [21])
        self.assertEqual(details["candidate_task_ids"], [31])
        self.assertEqual(details["candidate_reliability_study_ids"], [41])
        self.assertEqual(details["affected_report_ids"], [51])
        self.assertEqual(details["affected_reliability_report_ids"], [61])
        self.assertEqual(details["assessment_rationale"], item.assessment_rationale)
        self.assertEqual(details["evidence_reference"], "CERT-IMPACT-2026")
        self.assertEqual(details["disposition"], "report_restriction")
        self.assertEqual(details["review_notes"], item.review_notes)
        self.assertEqual(details["reviewed_by"], 4)
        self.assertEqual(details["reviewed_at"], item.reviewed_at.isoformat())


    def test_calibration_retest_attachment_locks_sample_before_other_rows(self):
        import asyncio

        original = SimpleNamespace(id=51, sample_id=17)
        sample = SimpleNamespace(id=17)

        class FakeDB:
            def __init__(self):
                self.get_calls = []
                self.scalar_calls = []

            async def get(self, model, record_id):
                self.get_calls.append((model.__name__, record_id))
                return original

            async def scalar(self, statement):
                self.scalar_calls.append(statement)
                return sample

        db = FakeDB()
        resolved_original, locked_sample = asyncio.run(
            _lock_calibration_retest_sample(db, 51)
        )
        self.assertIs(resolved_original, original)
        self.assertIs(locked_sample, sample)
        self.assertEqual(db.get_calls, [("LaboratoryOptocouplerTestRecord", 51)])
        self.assertEqual(len(db.scalar_calls), 1)
        sql = str(db.scalar_calls[0].compile(dialect=postgresql.dialect())).upper()
        self.assertIn("SAMPLES", sql)
        self.assertIn("FOR UPDATE", sql)

    def test_report_restriction_approval_locks_assessment_action_report_then_restriction(self):
        import asyncio

        restriction = SimpleNamespace(id=91, report_action_id=81, report_id=71)
        action = SimpleNamespace(id=81, assessment_id=61, report_id=71)
        assessment = SimpleNamespace(id=61)
        report = SimpleNamespace(id=71)

        class FakeDB:
            def __init__(self):
                self.lock_order = []

            async def get(self, model, record_id, **kwargs):
                if model.__name__ == "EquipmentCalibrationReportRestriction":
                    return restriction
                if model.__name__ == "EquipmentCalibrationImpactReportAction":
                    return action
                if model.__name__ == "LaboratoryOptocouplerReport":
                    self.lock_order.append("report")
                    self.assert_for_update = kwargs.get("with_for_update")
                    return report
                raise AssertionError(model.__name__)

            async def scalar(self, statement):
                sql = str(statement.compile(dialect=postgresql.dialect())).lower()
                if "equipment_calibration_impact_assessments" in sql:
                    self.lock_order.append("assessment")
                    return assessment
                if "equipment_calibration_impact_report_actions" in sql:
                    self.lock_order.append("action")
                    return action
                if "equipment_calibration_report_restrictions" in sql:
                    self.lock_order.append("restriction")
                    return restriction
                raise AssertionError(sql)

        db = FakeDB()
        locked, locked_action, locked_report = asyncio.run(
            _lock_calibration_report_restriction_for_approval(db, 91)
        )
        self.assertIs(locked, restriction)
        self.assertIs(locked_action, action)
        self.assertIs(locked_report, report)
        self.assertEqual(db.lock_order, ["assessment", "action", "report", "restriction"])
        self.assertTrue(db.assert_for_update)

    def test_report_restriction_release_locks_report_before_restriction(self):
        import asyncio

        restriction = SimpleNamespace(id=91, report_id=71)
        report = SimpleNamespace(id=71)

        class FakeDB:
            def __init__(self):
                self.lock_order = []

            async def get(self, model, record_id, **kwargs):
                assert not kwargs.get("with_for_update", False)
                return restriction

            async def scalar(self, statement):
                sql = str(statement.compile(dialect=postgresql.dialect())).lower()
                if "laboratory_optocoupler_reports" in sql:
                    self.lock_order.append("report")
                    return report
                if "equipment_calibration_report_restrictions" in sql:
                    self.lock_order.append("restriction")
                    return restriction
                raise AssertionError(sql)

        db = FakeDB()
        locked, locked_report = asyncio.run(
            _lock_calibration_report_restriction_for_release(db, 91)
        )
        self.assertIs(locked, restriction)
        self.assertIs(locked_report, report)
        self.assertEqual(db.lock_order, ["report", "restriction"])

    def test_calibration_report_restriction_query_uses_row_lock(self):
        sql = str(
            _locked_calibration_report_restriction_query(91).compile(
                dialect=postgresql.dialect()
            )
        ).lower()
        self.assertIn("equipment_calibration_report_restrictions", sql)
        self.assertIn("for update", sql)


    def test_calibration_retest_sample_lock_query_uses_row_lock(self):
        sql = str(
            _locked_equipment_retest_sample_query(17).compile(
                dialect=postgresql.dialect()
            )
        ).upper()
        self.assertIn("SAMPLES", sql)
        self.assertIn("FOR UPDATE", sql)


    def test_impact_query_scopes_equipment_and_calibration_window(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        end = datetime(2026, 3, 1, tzinfo=timezone.utc)
        query = _calibration_impact_query(equipment_id=7, start_at=start, end_at=end)
        sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("equipment_id = 7", sql)
        self.assertIn("measured_at >=", sql)
        self.assertIn("measured_at <=", sql)
        self.assertIn("JOIN samples", sql)
        self.assertIn("ORDER BY", sql)

    def test_calibration_impact_usage_query_captures_overlapping_equipment_sessions(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        end = datetime(2026, 3, 1, tzinfo=timezone.utc)
        query = _calibration_impact_usage_query(equipment_id=7, start_at=start, end_at=end)
        sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("equipment_id = 7", sql)
        self.assertIn("started_at <=", sql)
        self.assertIn("ended_at IS NULL", sql)
        self.assertIn("ended_at >=", sql)
        self.assertIn("ORDER BY", sql)

    def test_calibration_impact_usage_without_prior_pass_includes_open_and_historical_sessions(self):
        end = datetime(2026, 3, 1, tzinfo=timezone.utc)
        query = _calibration_impact_usage_query(equipment_id=7, start_at=None, end_at=end)
        sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("equipment_id = 7", sql)
        self.assertIn("started_at <=", sql)
        self.assertNotIn("ended_at >=", sql)

    def test_calibration_impact_reliability_study_query_captures_overlapping_runs(self):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        end = datetime(2026, 3, 1, tzinfo=timezone.utc)
        query = _calibration_impact_reliability_study_query(
            equipment_id=7, start_at=start, end_at=end,
        )
        sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("equipment_id = 7", sql)
        self.assertIn("started_at IS NOT NULL", sql)
        self.assertIn("started_at <=", sql)
        self.assertIn("completed_at IS NULL", sql)
        self.assertIn("completed_at >=", sql)
        self.assertIn("ORDER BY", sql)

    def test_calibration_impact_reliability_study_query_without_prior_pass_includes_history(self):
        end = datetime(2026, 3, 1, tzinfo=timezone.utc)
        query = _calibration_impact_reliability_study_query(
            equipment_id=7, start_at=None, end_at=end,
        )
        sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("started_at <=", sql)
        self.assertNotIn("completed_at >=", sql)

    def test_reliability_studies_and_reports_are_locked_for_snapshot(self):
        statements = [
            (_locked_calibration_impact_reliability_study_query(
                equipment_id=7, start_at=None,
                end_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
            ), "laboratory_reliability_studies"),
            (_locked_calibration_impact_reliability_reports_query({11, 12}), "laboratory_reliability_reports"),
        ]
        for statement, table_name in statements:
            sql = str(statement.compile(dialect=postgresql.dialect())).lower()
            self.assertIn("for update", sql)
            self.assertIn(table_name, sql)
            self.assertIn("order by", sql)

    def test_calibration_impact_snapshot_rejects_changed_reliability_scope(self):
        baseline = dict(
            recorded_test_ids=[1], current_test_ids={1},
            recorded_usage_ids=[2], current_usage_ids={2},
            recorded_task_ids=[3], current_task_ids={3},
            recorded_report_ids=[4], current_report_ids={4},
            recorded_reliability_study_ids=[5], current_reliability_study_ids={5},
            recorded_reliability_report_ids=[6], current_reliability_report_ids={6},
        )
        _validate_calibration_impact_snapshot(**baseline)
        for field, changed in (
            ("current_reliability_study_ids", {5, 8}),
            ("current_reliability_report_ids", {6, 9}),
        ):
            with self.subTest(field=field):
                values = dict(baseline)
                values[field] = changed
                with self.assertRaises(HTTPException) as conflict:
                    _validate_calibration_impact_snapshot(**values)
                self.assertEqual(conflict.exception.status_code, 409)

    def test_calibration_impact_usage_sessions_are_locked_for_snapshot(self):
        query = _locked_calibration_impact_usage_query(
            equipment_id=7,
            start_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            end_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
        )
        sql = str(query.compile(dialect=postgresql.dialect())).lower()
        self.assertIn("for update", sql)
        self.assertIn("equipment_usage_records", sql)

    def test_issued_report_trace_matches_original_record_ids_only(self):
        reports = [
            SimpleNamespace(
                id=11, report_code="OPTO-001", version=1, status="approved", sample_id=3,
                content={"observations": [{"record_id": 101}, {"record_id": 102}]},
            ),
            SimpleNamespace(
                id=12, report_code="OPTO-002", version=1, status="approved", sample_id=4,
                content={"observations": [{"record_id": 999}]},
            ),
            SimpleNamespace(
                id=13, report_code="OPTO-003", version=1, status="draft", sample_id=3,
                content={"observations": [{"record_id": 101}]},
            ),
        ]
        matches = _reports_referencing_test_records(reports[:2], {101})
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["report_id"], 11)
        self.assertEqual(matches[0]["linked_test_record_ids"], [101])
        self.assertTrue(matches[0]["review_required"])

    def test_report_trace_does_not_treat_boolean_json_values_as_record_ids(self):
        reports = [
            SimpleNamespace(
                id=21, report_code="OPTO-BOOL", version=1, status="approved", sample_id=3,
                content={"observations": [{"record_id": True}, {"record_id": False}]},
            ),
        ]
        self.assertEqual(_reports_referencing_test_records(reports, {1, 0}), [])

    def test_impact_assessment_review_rejects_changed_locked_evidence_scope(self):
        baseline = dict(
            recorded_test_ids=[1, 2], current_test_ids={1, 2},
            recorded_usage_ids=[3], current_usage_ids={3},
            recorded_task_ids=[4], current_task_ids={4},
            recorded_report_ids=[5], current_report_ids={5},
        )
        _validate_calibration_impact_snapshot(**baseline)
        for field, changed in (
            ("current_test_ids", {1, 2, 9}),
            ("current_usage_ids", {3, 8}),
            ("current_task_ids", {4, 7}),
            ("current_report_ids", {5, 6}),
        ):
            with self.subTest(field=field):
                values = dict(baseline)
                values[field] = changed
                with self.assertRaises(HTTPException) as conflict:
                    _validate_calibration_impact_snapshot(**values)
                self.assertEqual(conflict.exception.status_code, 409)

    def test_calibration_report_action_integrity_reports_missing_duplicate_and_out_of_scope_links(self):
        actions = [
            SimpleNamespace(id=10, report_id=1, action_type="revise"),
            SimpleNamespace(id=11, report_id=1, action_type="revise"),
            SimpleNamespace(id=12, report_id=99, action_type="revise"),
        ]
        warnings = _calibration_impact_report_action_integrity(
            candidate_report_ids=[1, 2], actions=actions, disposition="report_revision",
        )
        codes = {item["code"] for item in warnings}
        self.assertIn("duplicate_report_disposition_actions", codes)
        self.assertIn("missing_report_disposition_action", codes)
        self.assertIn("report_action_outside_affected_snapshot", codes)

    def test_calibration_report_action_integrity_checks_action_matches_disposition(self):
        warnings = _calibration_impact_report_action_integrity(
            candidate_report_ids=[1],
            actions=[SimpleNamespace(id=10, report_id=1, action_type="withdraw")],
            disposition="report_revision",
        )
        self.assertEqual([item["code"] for item in warnings], ["report_disposition_action_mismatch"])

    def test_calibration_report_action_integrity_rejects_corrupt_candidate_snapshot(self):
        warnings = _calibration_impact_report_action_integrity(
            candidate_report_ids=[1, True], actions=[], disposition="no_impact",
        )
        self.assertEqual(warnings, [{"code": "invalid_affected_report_snapshot"}])
    def test_impact_assessment_requires_independent_review(self):
        with self.assertRaises(HTTPException) as same_actor:
            _validate_impact_assessment_review(status="pending", created_by=4, actor_id=4)
        self.assertEqual(same_actor.exception.status_code, 403)
        with self.assertRaises(HTTPException) as already_reviewed:
            _validate_impact_assessment_review(status="reviewed", created_by=4, actor_id=5)
        self.assertEqual(already_reviewed.exception.status_code, 409)
        _validate_impact_assessment_review(status="pending", created_by=4, actor_id=5)

    def test_impact_query_without_prior_pass_covers_all_history_until_calibration(self):
        end = datetime(2026, 3, 1, tzinfo=timezone.utc)
        query = _calibration_impact_query(equipment_id=7, start_at=None, end_at=end)
        sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("equipment_id = 7", sql)
        self.assertIn("measured_at <=", sql)
        self.assertNotIn("measured_at >=", sql)

    def test_calibration_impact_workflow_rows_are_locked(self):
        statements = [
            (_locked_calibration_impact_assessment_query(8), "equipment_calibration_impact_assessments"),
            (_locked_calibration_report_action_query(9), "equipment_calibration_impact_report_actions"),
            (_locked_calibration_retest_work_item_query(10), "equipment_calibration_retest_work_items"),
        ]
        for statement, table_name in statements:
            sql = str(statement.compile(dialect=postgresql.dialect())).lower()
            self.assertIn("for update", sql)
            self.assertIn(table_name, sql)

    def test_calibration_impact_freezes_test_observations_and_issued_reports(self):
        end = datetime(2026, 3, 1, tzinfo=timezone.utc)
        statements = [
            (_locked_calibration_impact_query(equipment_id=7, start_at=None, end_at=end), "laboratory_optocoupler_test_records"),
            (_locked_calibration_impact_reports_query({3, 4}), "laboratory_optocoupler_reports"),
        ]
        for statement, table_name in statements:
            sql = str(statement.compile(dialect=postgresql.dialect())).lower()
            self.assertIn("for update", sql)
            self.assertIn(table_name, sql)

    def test_calibration_impact_nc_link_requires_review_and_open_nc(self):
        with self.assertRaises(HTTPException) as pending:
            _validate_calibration_impact_nc_link(assessment_status="pending", nc_status="open", already_linked=False)
        self.assertEqual(pending.exception.status_code, 409)
        with self.assertRaises(HTTPException) as closed:
            _validate_calibration_impact_nc_link(assessment_status="reviewed", nc_status="closed", already_linked=False)
        self.assertEqual(closed.exception.status_code, 409)
        with self.assertRaises(HTTPException) as duplicate:
            _validate_calibration_impact_nc_link(assessment_status="reviewed", nc_status="open", already_linked=True)
        self.assertEqual(duplicate.exception.status_code, 409)
        _validate_calibration_impact_nc_link(assessment_status="reviewed", nc_status="open", already_linked=False)

    def test_report_restriction_release_locks_delivery_and_notice_coverage_rows(self):
        statements = [
            (_locked_report_restriction_report_query(40), "laboratory_optocoupler_reports"),
            (_locked_report_restriction_delivery_query(41), "laboratory_optocoupler_report_deliveries"),
            (_locked_report_restriction_notice_query(42), "equipment_calibration_report_restriction_notices"),
        ]
        for statement, table_name in statements:
            sql = str(statement.compile(dialect=postgresql.dialect())).lower()
            self.assertIn("for update", sql)
            self.assertIn(table_name, sql)
            self.assertIn("order by", sql)

    def test_report_restriction_approval_requires_live_planned_action_and_issued_report(self):
        valid = dict(
            action_type="restrict", action_status="planned", action_report_id=10,
            restriction_report_id=10, report_status="approved",
        )
        _validate_calibration_report_restriction_approval(**valid)
        for field, value in (
            ("action_status", "completed"),
            ("action_type", "revise"),
            ("action_report_id", 11),
            ("report_status", "draft"),
            ("report_status", "recalled"),
        ):
            with self.subTest(field=field, value=value):
                invalid = dict(valid)
                invalid[field] = value
                with self.assertRaises(HTTPException) as conflict:
                    _validate_calibration_report_restriction_approval(**invalid)
                self.assertEqual(conflict.exception.status_code, 409)

    def test_report_action_must_match_reviewed_disposition_and_candidate(self):
        with self.assertRaises(HTTPException) as pending:
            _validate_calibration_report_action(assessment_status="pending", disposition="report_revision", action_type="revise", report_is_candidate=True, already_exists=False)
        self.assertEqual(pending.exception.status_code, 409)
        with self.assertRaises(HTTPException) as mismatch:
            _validate_calibration_report_action(assessment_status="reviewed", disposition="report_withdrawal", action_type="revise", report_is_candidate=True, already_exists=False)
        self.assertEqual(mismatch.exception.status_code, 422)
        with self.assertRaises(HTTPException) as not_candidate:
            _validate_calibration_report_action(assessment_status="reviewed", disposition="report_revision", action_type="revise", report_is_candidate=False, already_exists=False)
        self.assertEqual(not_candidate.exception.status_code, 422)
        _validate_calibration_report_action(assessment_status="reviewed", disposition="report_revision", action_type="revise", report_is_candidate=True, already_exists=False)

    def test_report_revision_cannot_close_before_customer_delivery_and_notice(self):
        with self.assertRaises(HTTPException) as missing_delivery:
            _validate_report_action_customer_closure(
                action_type="revise", original_delivery_count=2,
                replacement_delivery_count=1, customer_notice_count=1,
            )
        self.assertEqual(missing_delivery.exception.status_code, 409)
        with self.assertRaises(HTTPException) as missing_notice:
            _validate_report_action_customer_closure(
                action_type="revise", original_delivery_count=2,
                replacement_delivery_count=2, customer_notice_count=1,
            )
        self.assertEqual(missing_notice.exception.status_code, 409)
        _validate_report_action_customer_closure(
            action_type="revise", original_delivery_count=2,
            replacement_delivery_count=2, customer_notice_count=2,
        )

    def test_report_revision_requires_exact_one_to_one_delivery_and_notice_lineage(self):
        originals = [
            SimpleNamespace(id=10, report_id=1, recipient_name="QA A", recipient_email="a@example.com"),
            SimpleNamespace(id=11, report_id=1, recipient_name="QA B", recipient_email="b@example.com"),
        ]
        replacements = [
            SimpleNamespace(id=20, report_id=2, replaces_delivery_id=10, recipient_name="QA A", recipient_email="a@example.com"),
            SimpleNamespace(id=21, report_id=2, replaces_delivery_id=11, recipient_name="QA B", recipient_email="b@example.com"),
        ]
        notices = [
            SimpleNamespace(id=30, original_report_id=1, original_delivery_id=10,
                replacement_report_id=2, replacement_delivery_id=20,
                recipient_name="QA A", recipient_email="a@example.com"),
            SimpleNamespace(id=31, original_report_id=1, original_delivery_id=11,
                replacement_report_id=2, replacement_delivery_id=21,
                recipient_name="QA B", recipient_email="b@example.com"),
        ]
        _validate_calibration_report_revision_delivery_closure(
            original_deliveries=originals, replacement_deliveries=replacements,
            supersession_notices=notices,
        )

        swapped_notice = [notices[0], SimpleNamespace(
            id=31, original_report_id=1, original_delivery_id=11,
            replacement_report_id=2, replacement_delivery_id=20,
            recipient_name="QA B", recipient_email="b@example.com",
        )]
        for replacement_rows, notice_rows in (
            (replacements, notices[:1]),
            (replacements[:1] + [SimpleNamespace(
                id=21, report_id=2, replaces_delivery_id=10,
                recipient_name="QA B", recipient_email="b@example.com",
            )], notices),
            (replacements, swapped_notice),
            (replacements, [SimpleNamespace(
                id=30, original_report_id=1, original_delivery_id=10,
                replacement_report_id=2, replacement_delivery_id=20,
                recipient_name="Other QA", recipient_email="a@example.com",
            ), notices[1]]),
        ):
            with self.subTest(replacements=replacement_rows, notices=notice_rows):
                with self.assertRaises(HTTPException) as conflict:
                    _validate_calibration_report_revision_delivery_closure(
                        original_deliveries=originals,
                        replacement_deliveries=replacement_rows,
                        supersession_notices=notice_rows,
                    )
                self.assertEqual(conflict.exception.status_code, 409)

    def test_withdrawal_requires_recalled_status_and_notice_for_each_delivery(self):
        with self.assertRaises(HTTPException) as not_recalled:
            _validate_calibration_report_recall_closure(
                report_status="approved", original_delivery_count=2, recall_notice_count=2,
            )
        self.assertEqual(not_recalled.exception.status_code, 409)
        with self.assertRaises(HTTPException) as missing_notice:
            _validate_calibration_report_recall_closure(
                report_status="recalled", original_delivery_count=2, recall_notice_count=1,
            )
        self.assertEqual(missing_notice.exception.status_code, 409)
        _validate_calibration_report_recall_closure(
            report_status="recalled", original_delivery_count=2, recall_notice_count=2,
        )

    def test_no_action_can_close_with_documented_evidence(self):
        _validate_report_action_customer_closure(
            action_type="no_action", original_delivery_count=0,
            replacement_delivery_count=0, customer_notice_count=0,
        )

    def test_withdraw_restrict_and_retest_cannot_be_closed_as_generic_evidence(self):
        for action_type in ("restrict", "retest"):
            with self.subTest(action_type=action_type):
                with self.assertRaises(HTTPException) as blocked:
                    _validate_report_action_customer_closure(
                        action_type=action_type, original_delivery_count=0,
                        replacement_delivery_count=0, customer_notice_count=0,
                    )
                self.assertEqual(blocked.exception.status_code, 409)

    def test_replacement_report_must_supersede_same_sample_and_be_approved(self):
        original = SimpleNamespace(id=10, sample_id=7)
        replacement = SimpleNamespace(id=11, sample_id=7, supersedes_report_id=10, status="approved")
        _validate_replacement_report(action_type="revise", original_report=original, replacement_report=replacement)
        wrong = SimpleNamespace(id=12, sample_id=8, supersedes_report_id=10, status="approved")
        with self.assertRaises(HTTPException) as wrong_sample:
            _validate_replacement_report(action_type="revise", original_report=original, replacement_report=wrong)
        self.assertEqual(wrong_sample.exception.status_code, 422)
        pending = SimpleNamespace(id=13, sample_id=7, supersedes_report_id=10, status="draft")
        with self.assertRaises(HTTPException) as not_approved:
            _validate_replacement_report(action_type="revise", original_report=original, replacement_report=pending)
        self.assertEqual(not_approved.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()



class EquipmentCalibrationImpactDatabaseConstraintTests(unittest.TestCase):
    def test_assessment_persists_usage_and_task_trace_snapshots(self):
        columns = set(EquipmentCalibrationImpactAssessment.__table__.columns.keys())
        self.assertIn("candidate_usage_record_ids", columns)
        self.assertIn("candidate_task_ids", columns)
        self.assertIn("candidate_reliability_study_ids", columns)
        self.assertIn("affected_reliability_report_ids", columns)

    def test_one_assessment_per_calibration_is_database_enforced(self):
        unique_columns = {
            tuple(column.name for column in constraint.columns)
            for constraint in EquipmentCalibrationImpactAssessment.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("calibration_id",), unique_columns)

    def test_calibration_impact_snapshot_rejects_boolean_nonpositive_and_duplicate_ids(self):
        baseline = dict(
            recorded_test_ids=[1], current_test_ids={1},
            recorded_usage_ids=[2], current_usage_ids={2},
            recorded_task_ids=[3], current_task_ids={3},
            recorded_report_ids=[4], current_report_ids={4},
            recorded_reliability_study_ids=[5], current_reliability_study_ids={5},
            recorded_reliability_report_ids=[6], current_reliability_report_ids={6},
        )
        for field, invalid in (
            ("recorded_test_ids", [True]),
            ("recorded_usage_ids", [0]),
            ("recorded_task_ids", [-1]),
            ("recorded_report_ids", [4, 4]),
            ("recorded_reliability_study_ids", [False]),
            ("recorded_reliability_report_ids", ["6"]),
        ):
            with self.subTest(field=field, invalid=invalid):
                values = dict(baseline)
                values[field] = invalid
                with self.assertRaises(HTTPException) as conflict:
                    _validate_calibration_impact_snapshot(**values)
                self.assertEqual(conflict.exception.status_code, 409)



def _calibration_impact_model_guard_item():
    from sqlalchemy.orm.attributes import set_committed_value

    item = EquipmentCalibrationImpactAssessment(
        id=901, equipment_id=7, calibration_id=8,
        candidate_test_record_ids=[], candidate_usage_record_ids=[],
        candidate_task_ids=[], candidate_reliability_study_ids=[],
        affected_report_ids=[], affected_reliability_report_ids=[],
        assessment_rationale="Out-of-tolerance certificate requires impact review",
        evidence_reference="CAL-EVIDENCE-901", status="pending",
        disposition=None, review_notes=None, created_by=4,
        reviewed_by=None, reviewed_at=None,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    return item


def test_calibration_impact_model_review_requires_independent_aware_reviewer():
    from app.models.core import _guard_calibration_impact_assessment_update

    valid = _calibration_impact_model_guard_item()
    valid.status = "reviewed"
    valid.disposition = "no_impact"
    valid.review_notes = "Reviewed affected records and supporting calibration evidence"
    valid.reviewed_by = 5
    valid.reviewed_at = datetime.now(timezone.utc)
    _guard_calibration_impact_assessment_update(None, None, valid)

    same_author = _calibration_impact_model_guard_item()
    same_author.status = "reviewed"
    same_author.disposition = "no_impact"
    same_author.review_notes = "Reviewed affected records and supporting calibration evidence"
    same_author.reviewed_by = 4
    same_author.reviewed_at = datetime.now(timezone.utc)
    with unittest.TestCase().assertRaisesRegex(ValueError, "independent reviewer"):
        _guard_calibration_impact_assessment_update(None, None, same_author)

    naive_time = _calibration_impact_model_guard_item()
    naive_time.status = "reviewed"
    naive_time.disposition = "no_impact"
    naive_time.review_notes = "Reviewed affected records and supporting calibration evidence"
    naive_time.reviewed_by = 5
    naive_time.reviewed_at = datetime(2026, 12, 10, 10, 0)
    with unittest.TestCase().assertRaisesRegex(ValueError, "timezone-aware"):
        _guard_calibration_impact_assessment_update(None, None, naive_time)


def test_calibration_impact_model_review_rejects_invalid_reviewer_and_disposition():
    from app.models.core import _guard_calibration_impact_assessment_update

    for reviewer in (True, 0, -1):
        item = _calibration_impact_model_guard_item()
        item.status = "reviewed"
        item.disposition = "no_impact"
        item.review_notes = "Reviewed affected records and supporting calibration evidence"
        item.reviewed_by = reviewer
        item.reviewed_at = datetime.now(timezone.utc)
        with unittest.TestCase().assertRaisesRegex(ValueError, "independent reviewer"):
            _guard_calibration_impact_assessment_update(None, None, item)

    item = _calibration_impact_model_guard_item()
    item.status = "reviewed"
    item.disposition = "unknown"
    item.review_notes = "Reviewed affected records and supporting calibration evidence"
    item.reviewed_by = 5
    item.reviewed_at = datetime.now(timezone.utc)
    with unittest.TestCase().assertRaisesRegex(ValueError, "valid disposition"):
        _guard_calibration_impact_assessment_update(None, None, item)


class CalibrationReportRestrictionModelProvenanceTests(unittest.TestCase):
    def _action(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.core import EquipmentCalibrationImpactReportAction

        item = EquipmentCalibrationImpactReportAction(
            id=991, assessment_id=7, report_id=8, action_type="revise",
            status="planned", rationale="Revise the affected customer report after impact review",
            evidence_reference=None, replacement_report_id=9,
            created_by=40, created_at=datetime.now(timezone.utc),
            completed_by=None, completed_at=None,
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        return item

    def _restriction(self, status="pending"):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.core import EquipmentCalibrationReportRestriction

        item = EquipmentCalibrationReportRestriction(
            id=992, report_action_id=991, report_id=8,
            restriction_scope="Customer use pending completion of calibration impact review",
            reason="Potential impact from an out-of-tolerance calibration result",
            effective_at=datetime.now(timezone.utc), expires_at=None,
            status=status, created_by=40, created_at=datetime.now(timezone.utc),
            approved_by=None, approved_at=None, approval_notes=None,
            released_by=None, released_at=None, release_reason=None, release_evidence=None,
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        return item

    def test_report_action_completion_requires_independent_actor_and_aware_time(self):
        from app.models.core import _guard_calibration_impact_report_action_update

        item = self._action()
        item.status = "completed"
        item.evidence_reference = "REVISION-991"
        item.completed_by = 41
        item.completed_at = datetime.now(timezone.utc)
        _guard_calibration_impact_report_action_update(None, None, item)

        for actor in (40, True, 0, -1):
            invalid = self._action()
            invalid.status = "completed"
            invalid.evidence_reference = "REVISION-991"
            invalid.completed_by = actor
            invalid.completed_at = datetime.now(timezone.utc)
            with self.assertRaisesRegex(ValueError, "independent positive actor"):
                _guard_calibration_impact_report_action_update(None, None, invalid)

    def test_report_restriction_approval_requires_independent_reviewer(self):
        from app.models.core import _guard_calibration_report_restriction_update

        item = self._restriction()
        item.status = "active"
        item.approved_by = 41
        item.approved_at = datetime.now(timezone.utc)
        item.approval_notes = "Independent review confirms the restriction is necessary"
        _guard_calibration_report_restriction_update(None, None, item)

        same_author = self._restriction()
        same_author.status = "active"
        same_author.approved_by = 40
        same_author.approved_at = datetime.now(timezone.utc)
        same_author.approval_notes = "Independent review confirms the restriction is necessary"
        with self.assertRaisesRegex(ValueError, "independent reviewer"):
            _guard_calibration_report_restriction_update(None, None, same_author)

    def test_report_restriction_release_requires_third_party_and_evidence(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.core import _guard_calibration_report_restriction_update

        item = self._restriction("active")
        set_committed_value(item, "approved_by", 41)
        item.status = "released"
        item.released_by = 42
        item.released_at = datetime.now(timezone.utc)
        item.release_reason = "The customer restriction is no longer necessary"
        item.release_evidence = "NOTICE-ACK-992"
        _guard_calibration_report_restriction_update(None, None, item)

        same_approver = self._restriction("active")
        set_committed_value(same_approver, "approved_by", 41)
        same_approver.status = "released"
        same_approver.released_by = 41
        same_approver.released_at = datetime.now(timezone.utc)
        same_approver.release_reason = "The customer restriction is no longer necessary"
        same_approver.release_evidence = "NOTICE-ACK-992"
        with self.assertRaisesRegex(ValueError, "independent actor"):
            _guard_calibration_report_restriction_update(None, None, same_approver)



def _calibration_restriction_notice_model_guard_item():
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.core import EquipmentCalibrationReportRestrictionNotice

    item = EquipmentCalibrationReportRestrictionNotice(
        id=991, restriction_id=12, original_delivery_id=13,
        channel="email", recipient_name="Customer QA",
        recipient_email="qa@example.invalid",
        sent_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        evidence_reference="NOTICE-991", notes="Notice sent",
        recorded_by=4, created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        acknowledged_at=None, acknowledged_by_name=None,
        acknowledgement_reference=None, acknowledgement_recorded_by=None,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    return item


def test_calibration_restriction_notice_acknowledgement_requires_complete_aware_provenance():
    from app.models.core import _guard_calibration_restriction_notice_acknowledgement

    valid = _calibration_restriction_notice_model_guard_item()
    valid.acknowledged_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
    valid.acknowledged_by_name = "Customer QA"
    valid.acknowledgement_reference = "ACK-991"
    valid.acknowledgement_recorded_by = 7
    _guard_calibration_restriction_notice_acknowledgement(None, None, valid)

    invalid_cases = (
        ("acknowledged_at", datetime(2026, 12, 2, 10, 0)),
        ("acknowledged_at", datetime(2026, 11, 30, tzinfo=timezone.utc)),
        ("acknowledged_by_name", "   "),
        ("acknowledgement_reference", "   "),
        ("acknowledgement_recorded_by", True),
        ("acknowledgement_recorded_by", 0),
    )
    for field, value in invalid_cases:
        with unittest.TestCase().subTest(field=field, value=value):
            item = _calibration_restriction_notice_model_guard_item()
            item.acknowledged_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
            item.acknowledged_by_name = "Customer QA"
            item.acknowledgement_reference = "ACK-991"
            item.acknowledgement_recorded_by = 7
            setattr(item, field, value)
            with unittest.TestCase().assertRaises(ValueError):
                _guard_calibration_restriction_notice_acknowledgement(None, None, item)



def test_calibration_restriction_notice_acknowledgement_rejects_naive_delivery_timestamp():
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.core import _guard_calibration_restriction_notice_acknowledgement

    item = _calibration_restriction_notice_model_guard_item()
    set_committed_value(item, "sent_at", datetime(2026, 12, 1, 10, 0))
    item.acknowledged_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
    item.acknowledged_by_name = "Customer QA"
    item.acknowledgement_reference = "ACK-991"
    item.acknowledgement_recorded_by = 7
    with unittest.TestCase().assertRaisesRegex(ValueError, "timezone-aware"):
        _guard_calibration_restriction_notice_acknowledgement(None, None, item)

class CalibrationRetestClosureIndependenceTests(unittest.TestCase):
    def test_closure_requires_actor_independent_of_all_prior_roles(self):
        common = dict(
            status="reviewed", verdict="pass", creator_id=1, assignee_id=2,
            reviewer_id=3, result_recorder_id=4,
        )
        _validate_calibration_retest_closure(actor_id=5, **common)
        for actor_id in (1, 2, 3, 4):
            with self.subTest(actor_id=actor_id):
                with self.assertRaises(HTTPException) as caught:
                    _validate_calibration_retest_closure(actor_id=actor_id, **common)
                self.assertEqual(caught.exception.status_code, 403)

    def test_closure_still_requires_reviewed_passing_retest(self):
        common = dict(
            actor_id=5, creator_id=1, assignee_id=2, reviewer_id=3,
            result_recorder_id=4,
        )
        for status, verdict in (("result_imported", "pass"), ("reviewed", "fail")):
            with self.subTest(status=status, verdict=verdict):
                with self.assertRaises(HTTPException) as caught:
                    _validate_calibration_retest_closure(status=status, verdict=verdict, **common)
                self.assertEqual(caught.exception.status_code, 409)


class CalibrationRestrictionCustomerNoticeCoverageTests(unittest.TestCase):
    def test_release_requires_notice_for_each_original_delivery(self):
        from app.api.equipment import _validate_restriction_release_customer_notices

        _validate_restriction_release_customer_notices(
            original_delivery_ids={11, 12, 13},
            notified_delivery_ids={11, 12, 13, 99},
        )

    def test_release_rejects_any_original_delivery_without_notice(self):
        from app.api.equipment import _validate_restriction_release_customer_notices

        with self.assertRaises(HTTPException) as caught:
            _validate_restriction_release_customer_notices(
                original_delivery_ids={11, 12, 13},
                notified_delivery_ids={11, 13},
            )
        self.assertEqual(caught.exception.status_code, 409)
        self.assertIn("12", str(caught.exception.detail))

    def test_release_without_original_deliveries_needs_no_customer_notice(self):
        from app.api.equipment import _validate_restriction_release_customer_notices

        _validate_restriction_release_customer_notices(
            original_delivery_ids=set(),
            notified_delivery_ids=set(),
        )
