"""Independent return-to-service controls for laboratory equipment."""
import unittest
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.api.core import _validate_no_pending_equipment_calibration_impact

from app.api.equipment import (
    CalibrationCreate,
    CheckCreate,
    MaintenanceCreate,
    _validate_equipment_return_to_service, _validate_no_pending_calibration_impact_assessments, _maintenance_audit_details,
    _should_apply_calibration_to_equipment_state,
    _should_apply_maintenance_to_equipment_state,
    _latest_equipment_calibration_query,
    _latest_equipment_check_query,
    _latest_equipment_maintenance_query,
    _validate_equipment_not_in_use,
    _locked_equipment_query as _locked_equipment_query_for_certificate_upload,
)


class PendingEquipmentCalibrationTaskStartTests(unittest.TestCase):
    def test_new_equipment_tasks_are_blocked_while_assessment_is_pending(self):
        with self.assertRaises(HTTPException) as raised:
            _validate_no_pending_equipment_calibration_impact(assessment_ids=[18, 4, 18])
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("4, 18", raised.exception.detail)

    def test_new_equipment_tasks_are_allowed_after_pending_reviews_are_cleared(self):
        _validate_no_pending_equipment_calibration_impact(assessment_ids=[])


class EquipmentUsageQuarantineClosureTests(unittest.TestCase):
    def test_cancelled_task_keeps_equipment_out_of_service(self):
        from app.api.core import _equipment_status_after_task_usage_close
        self.assertEqual(
            _equipment_status_after_task_usage_close(
                current_status="out_of_service", end_status="cancelled",
            ),
            "out_of_service",
        )

    def test_completed_task_cannot_clear_equipment_quarantine(self):
        from app.api.core import _equipment_status_after_task_usage_close
        with self.assertRaises(HTTPException) as raised:
            _equipment_status_after_task_usage_close(
                current_status="out_of_service", end_status="completed",
            )
        self.assertEqual(raised.exception.status_code, 409)

    def test_normal_task_closure_releases_equipment(self):
        from app.api.core import _equipment_status_after_task_usage_close
        self.assertEqual(
            _equipment_status_after_task_usage_close(
                current_status="in_use", end_status="completed",
            ),
            "available",
        )

    def test_active_usage_cannot_be_closed_if_equipment_was_already_marked_available(self):
        from app.api.core import _equipment_status_after_task_usage_close
        with self.assertRaises(HTTPException) as raised:
            _equipment_status_after_task_usage_close(
                current_status="available", end_status="completed",
            )
        self.assertEqual(raised.exception.status_code, 409)


class PendingCalibrationImpactReleaseTests(unittest.TestCase):
    def test_return_to_service_is_blocked_until_all_impact_assessments_are_reviewed(self):
        with self.assertRaises(HTTPException) as raised:
            _validate_no_pending_calibration_impact_assessments(assessment_ids=[12, 7, 12])
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("7, 12", raised.exception.detail)

    def test_return_to_service_is_allowed_when_no_pending_assessments_remain(self):
        _validate_no_pending_calibration_impact_assessments(assessment_ids=[])


class EquipmentCalibrationTaskSnapshotTests(unittest.TestCase):
    def test_task_start_snapshot_preserves_calibration_and_certificate_archive_identity(self):
        from types import SimpleNamespace
        from app.api.core import _equipment_calibration_start_snapshot

        equipment = SimpleNamespace(
            id=7, equipment_code="EQ-OPTO-001",
            calibration_due_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
            maintenance_due_at=None,
        )
        calibration = SimpleNamespace(
            id=41, certificate_number="CAL-2026-041", result="pass",
            calibrated_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            valid_until=datetime(2027, 1, 1, tzinfo=timezone.utc),
            certificate_reference="CERT-REF-041",
        )
        certificate = SimpleNamespace(
            id=52, file_name="CAL-2026-041.pdf", content_type="application/pdf",
            size_bytes=2048, sha256="a" * 64,
            uploaded_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
        )

        snapshot = _equipment_calibration_start_snapshot(
            equipment=equipment, calibration=calibration,
            certificate_file=certificate,
        )

        self.assertEqual(snapshot["equipment_code"], "EQ-OPTO-001")
        self.assertEqual(snapshot["calibration_record_id"], 41)
        self.assertEqual(snapshot["calibration_certificate_number"], "CAL-2026-041")
        self.assertEqual(snapshot["calibration_result"], "pass")
        self.assertEqual(snapshot["calibration_valid_until"], "2027-01-01T00:00:00+00:00")
        self.assertEqual(snapshot["certificate_archive"]["file_id"], 52)
        self.assertEqual(snapshot["certificate_archive"]["sha256"], "a" * 64)

    def test_task_start_snapshot_explicitly_records_missing_certificate_archive(self):
        from types import SimpleNamespace
        from app.api.core import _equipment_calibration_start_snapshot

        equipment = SimpleNamespace(
            id=8, equipment_code="EQ-OPTO-002",
            calibration_due_at=None, maintenance_due_at=None,
        )
        snapshot = _equipment_calibration_start_snapshot(
            equipment=equipment, calibration=None, certificate_file=None,
        )

        self.assertIsNone(snapshot["calibration_record_id"])
        self.assertIsNone(snapshot["certificate_archive"])


class EquipmentStatusTransitionTests(unittest.TestCase):
    def test_out_of_service_equipment_cannot_bypass_return_workflow(self):
        from app.api.core import _validate_equipment_status_transition

        for new_status in ("available", "in_use"):
            with self.subTest(new_status=new_status):
                with self.assertRaises(HTTPException) as ctx:
                    _validate_equipment_status_transition(old_status="out_of_service", new_status=new_status)
                self.assertEqual(ctx.exception.status_code, 409)

        _validate_equipment_status_transition(old_status="out_of_service", new_status="retired")

    def test_retired_equipment_cannot_be_reactivated(self):
        from app.api.core import _validate_equipment_status_transition

        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_status_transition(old_status="retired", new_status="available")
        self.assertEqual(ctx.exception.status_code, 409)
        _validate_equipment_status_transition(old_status="retired", new_status="retired")


    def test_active_equipment_usage_blocks_out_of_service_and_retirement(self):
        from app.api.core import _validate_equipment_status_transition

        for new_status in ("out_of_service", "retired"):
            with self.subTest(new_status=new_status):
                with self.assertRaises(HTTPException) as ctx:
                    _validate_equipment_status_transition(
                        old_status="available", new_status=new_status, active_usage_id=73,
                    )
                self.assertEqual(ctx.exception.status_code, 409)

        _validate_equipment_status_transition(
            old_status="available", new_status="out_of_service", active_usage_id=None,
        )

    def test_equipment_in_use_state_is_task_managed_and_cannot_be_manually_released(self):
        from app.api.core import _validate_equipment_status_transition

        with self.assertRaises(HTTPException) as manual_start:
            _validate_equipment_status_transition(old_status="available", new_status="in_use")
        self.assertEqual(manual_start.exception.status_code, 409)

        with self.assertRaises(HTTPException) as manual_release:
            _validate_equipment_status_transition(
                old_status="in_use", new_status="available", active_usage_id=73,
            )
        self.assertEqual(manual_release.exception.status_code, 409)

        _validate_equipment_status_transition(
            old_status="in_use", new_status="available", active_usage_id=None,
        )

    def test_active_usage_lookup_is_locked_during_equipment_status_change(self):
        from app.api.core import _active_equipment_usage_query

        sql = str(_active_equipment_usage_query(7).compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
        self.assertIn("equipment_usage_records", sql)
        self.assertIn("equipment_id = 7", sql)
        self.assertIn("ended_at is null", sql)
        self.assertIn("for update", sql)


class EquipmentReturnActiveUsageTests(unittest.TestCase):
    def test_active_usage_query_locks_only_open_sessions_for_the_equipment(self):
        from sqlalchemy.dialects import postgresql
        from app.api.equipment import _active_equipment_usage_query

        sql = str(
            _active_equipment_usage_query(7).compile(
                dialect=postgresql.dialect(),
                compile_kwargs={"literal_binds": True},
            )
        ).lower()
        self.assertIn("equipment_usage_records", sql)
        self.assertIn("equipment_id = 7", sql)
        self.assertIn("ended_at is null", sql)
        self.assertIn("for update", sql)

    def test_return_to_service_rejects_an_open_task_usage_record(self):
        from app.api.equipment import _validate_no_active_equipment_usage

        _validate_no_active_equipment_usage(None)
        with self.assertRaises(HTTPException) as raised:
            _validate_no_active_equipment_usage(73)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("active test task usage", raised.exception.detail)


class EquipmentReturnEvidenceLockTests(unittest.TestCase):
    def test_return_to_service_locks_latest_evidence_with_deterministic_tiebreakers(self):
        statements = [
            (_latest_equipment_calibration_query(7), "equipment_calibrations", "calibrated_at"),
            (_latest_equipment_check_query(7), "equipment_checks", "checked_at"),
            (_latest_equipment_maintenance_query(7), "equipment_maintenance", "performed_at"),
        ]
        for statement, table_name, timestamp_column in statements:
            with self.subTest(table=table_name):
                sql = str(statement.compile(dialect=postgresql.dialect())).lower()
                self.assertIn(table_name, sql)
                self.assertIn("for update", sql)
                self.assertIn(f"{timestamp_column} desc", sql)
                self.assertIn("id desc", sql)
                self.assertIn("limit", sql)


class EquipmentReturnToServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.valid = dict(
            status="out_of_service",
            calibration_result="pass",
            calibration_valid_until=self.now + timedelta(days=30),
            check_result="pass",
            calibration_recorder_id=11,
            check_performer_id=12,
            maintenance_performer_id=13,
            actor_id=99,
            now=self.now,
        )

    def test_independent_approval_with_current_pass_records(self):
        _validate_equipment_return_to_service(**self.valid)

    def test_cannot_return_without_passing_calibration(self):
        args = {**self.valid, "calibration_result": "fail"}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_maintenance_audit_captures_work_and_schedule_details(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        performed_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        next_due_at = datetime(2027, 1, 1, tzinfo=timezone.utc)
        equipment = SimpleNamespace(
            id=7, equipment_code="EQ-OPTO-001", name="Optical power meter",
            status="available", maintenance_due_at=next_due_at,
        )
        item = SimpleNamespace(
            id=31, maintenance_type="preventive",
            description="Clean and inspect optical measurement fixture",
            performed_at=performed_at, next_due_at=next_due_at, performed_by=12,
        )
        details = _maintenance_audit_details(equipment=equipment, item=item)
        self.assertEqual(details["equipment_code"], "EQ-OPTO-001")
        self.assertEqual(details["maintenance_id"], 31)
        self.assertEqual(details["description"], "Clean and inspect optical measurement fixture")
        self.assertEqual(details["performed_at"], performed_at.isoformat())
        self.assertEqual(details["next_due_at"], next_due_at.isoformat())

    def test_cannot_return_with_expired_calibration(self):
        args = {**self.valid, "calibration_valid_until": self.now - timedelta(seconds=1)}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_latest_failed_or_conditional_check_blocks_return(self):
        args = {**self.valid, "check_result": "conditional"}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_return_to_service_requires_a_recorded_passing_intermediate_check(self):
        args = {**self.valid, "check_result": None}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("passing intermediate check", ctx.exception.detail)

    def test_calibration_or_check_performer_cannot_approve_return(self):
        args = {**self.valid, "actor_id": 11}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_only_out_of_service_equipment_can_use_return_workflow(self):
        args = {**self.valid, "status": "available"}
        with self.assertRaises(HTTPException) as ctx:
            _validate_equipment_return_to_service(**args)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_calibration_date_cannot_be_in_future(self):
        with self.assertRaises(ValidationError):
            CalibrationCreate(
                certificate_number="CAL-001",
                calibrated_at=self.now + timedelta(days=1),
                valid_until=self.now + timedelta(days=30),
                result="pass",
            )

    def test_calibration_validity_must_follow_calibration_date(self):
        with self.assertRaises(ValidationError):
            CalibrationCreate(
                certificate_number="CAL-002",
                calibrated_at=self.now - timedelta(days=2),
                valid_until=self.now - timedelta(days=3),
                result="pass",
            )

    def test_check_and_maintenance_dates_cannot_be_in_future(self):
        with self.assertRaises(ValidationError):
            CheckCreate(
                check_type="daily",
                checked_at=self.now + timedelta(days=1),
                result="pass",
                observations="Normal",
            )
        with self.assertRaises(ValidationError):
            MaintenanceCreate(
                maintenance_type="repair",
                description="Repair completed",
                performed_at=self.now + timedelta(days=1),
            )

    def test_next_maintenance_due_must_follow_performance(self):
        with self.assertRaises(ValidationError):
            MaintenanceCreate(
                maintenance_type="preventive",
                description="Routine maintenance",
                performed_at=self.now - timedelta(days=1),
                next_due_at=self.now - timedelta(days=2),
            )

    def test_calibration_validity_compares_naive_and_aware_datetimes_as_utc(self):
        calibration = CalibrationCreate(
            certificate_number="CAL-TZ-001",
            calibrated_at=(self.now - timedelta(days=1)).replace(tzinfo=None),
            valid_until=self.now + timedelta(days=30),
            result="pass",
        )
        self.assertEqual(calibration.calibrated_at.tzinfo, None)
        self.assertEqual(calibration.valid_until, self.now + timedelta(days=30))


    def test_backdated_calibration_does_not_replace_current_calibration_state(self):
        latest = self.now - timedelta(days=2)
        older = self.now - timedelta(days=10)
        self.assertFalse(_should_apply_calibration_to_equipment_state(
            calibrated_at=older, latest_calibrated_at=latest,
        ))

    def test_latest_calibration_can_update_current_equipment_state(self):
        latest = self.now - timedelta(days=2)
        same_instant = latest.replace(tzinfo=None)
        self.assertTrue(_should_apply_calibration_to_equipment_state(
            calibrated_at=same_instant, latest_calibrated_at=latest,
        ))

    def test_first_calibration_can_update_equipment_state(self):
        self.assertTrue(_should_apply_calibration_to_equipment_state(
            calibrated_at=self.now - timedelta(days=1), latest_calibrated_at=None,
        ))


    def test_backdated_maintenance_does_not_replace_current_maintenance_schedule(self):
        latest = self.now - timedelta(days=2)
        older = self.now - timedelta(days=10)
        self.assertFalse(_should_apply_maintenance_to_equipment_state(
            performed_at=older, latest_performed_at=latest,
        ))

    def test_latest_maintenance_can_update_current_schedule(self):
        latest = self.now - timedelta(days=2)
        same_instant = latest.replace(tzinfo=None)
        self.assertTrue(_should_apply_maintenance_to_equipment_state(
            performed_at=same_instant, latest_performed_at=latest,
        ))

    def test_first_maintenance_can_update_schedule(self):
        self.assertTrue(_should_apply_maintenance_to_equipment_state(
            performed_at=self.now - timedelta(days=1), latest_performed_at=None,
        ))


class EquipmentReturnCalibrationCertificateArchiveTests(unittest.TestCase):
    def test_return_allows_calibration_without_uploaded_certificate_archive(self):
        from pathlib import Path
        from app.api.equipment import _require_calibration_certificate_archive_integrity

        result = _require_calibration_certificate_archive_integrity(
            certificate_file=None, storage_root=Path("/nonexistent/calibration-archive"),
        )
        self.assertEqual(result["archive_status"], "not_archived")
        self.assertIsNone(result["file_id"])

    def test_return_requires_archived_certificate_bytes_to_match_recorded_digest(self):
        import hashlib
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from app.api.equipment import _require_calibration_certificate_archive_integrity

        content = b"%PDF-1.7\\ncalibration certificate\\n"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "certificate.bin").write_bytes(content)
            item = SimpleNamespace(
                id=52, storage_key="certificate.bin", size_bytes=len(content),
                sha256=hashlib.sha256(content).hexdigest(),
                file_name="CAL-2026-041.pdf",
            )
            result = _require_calibration_certificate_archive_integrity(
                certificate_file=item, storage_root=root,
            )
            self.assertEqual(result["archive_status"], "verified")
            self.assertEqual(result["file_id"], 52)
            self.assertEqual(result["sha256"], item.sha256)

    def test_return_blocks_missing_or_corrupted_archived_certificate(self):
        import hashlib
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from app.api.equipment import _require_calibration_certificate_archive_integrity

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            content = b"%PDF-1.7\\nvalid certificate\\n"
            (root / "certificate.bin").write_bytes(content)
            base = dict(
                id=53, storage_key="certificate.bin", size_bytes=len(content),
                sha256=hashlib.sha256(content).hexdigest(),
                file_name="CAL-2026-042.pdf",
            )
            (root / "certificate.bin").write_bytes(b"%PDF-1.7\\ncorrupted\\n")
            with self.assertRaises(HTTPException) as corrupted:
                _require_calibration_certificate_archive_integrity(
                    certificate_file=SimpleNamespace(**base), storage_root=root,
                )
            self.assertEqual(corrupted.exception.status_code, 409)

            (root / "certificate.bin").unlink()
            with self.assertRaises(HTTPException) as missing:
                _require_calibration_certificate_archive_integrity(
                    certificate_file=SimpleNamespace(**base), storage_root=root,
                )
            self.assertEqual(missing.exception.status_code, 409)

    def test_return_blocks_certificate_archive_path_traversal(self):
        import hashlib
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from app.api.equipment import _require_calibration_certificate_archive_integrity

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "archive"
            root.mkdir()
            outside = Path(directory) / "outside.pdf"
            outside.write_bytes(b"%PDF-1.7\\n")
            item = SimpleNamespace(
                id=54, storage_key="../outside.pdf", size_bytes=outside.stat().st_size,
                sha256=hashlib.sha256(outside.read_bytes()).hexdigest(),
                file_name="CAL-2026-043.pdf",
            )
            with self.assertRaises(HTTPException) as raised:
                _require_calibration_certificate_archive_integrity(
                    certificate_file=item, storage_root=root,
                )
            self.assertEqual(raised.exception.status_code, 409)


class EquipmentEvidenceUseStateTests(unittest.TestCase):
    def test_calibration_check_and_maintenance_evidence_block_in_use_equipment(self):
        with self.assertRaises(HTTPException) as raised:
            _validate_equipment_not_in_use("in_use")
        self.assertEqual(raised.exception.status_code, 409)

    def test_evidence_can_be_recorded_for_non_in_use_equipment_states(self):
        for status in ("available", "out_of_service", "maintenance", "retired"):
            _validate_equipment_not_in_use(status)


class EquipmentCertificateUploadLockTests(unittest.TestCase):
    def test_certificate_upload_locks_equipment_parent_before_calibration(self):
        statement = _locked_equipment_query_for_certificate_upload(27)
        compiled = str(statement.compile(dialect=postgresql.dialect()))
        self.assertIn("equipment.id = %(id_1)s", compiled)
        self.assertIn("FOR UPDATE", compiled)


if __name__ == "__main__":
    unittest.main()
