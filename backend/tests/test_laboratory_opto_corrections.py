import unittest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.laboratory_opto_corrections import CorrectionCreate, CorrectionReview, check_correction_review, check_correction_source_consistency, check_correction_snapshot_values, check_report_snapshot_integrity, check_correction_snapshot_observation, check_correction_complaint_status, correction_audit_details


class OptocouplerDataCorrectionTests(unittest.TestCase):

    def test_report_delivery_lookup_is_deterministic_and_locked(self):
        from app.api.laboratory_opto_corrections import _locked_report_delivery_query

        statement = _locked_report_delivery_query(42)
        sql = str(statement.compile(
            dialect=__import__("sqlalchemy.dialects.postgresql", fromlist=["dialect"]).dialect(),
            compile_kwargs={"literal_binds": True},
        ))
        self.assertIn("WHERE laboratory_optocoupler_report_deliveries.report_id = 42", sql)
        self.assertIn("ORDER BY laboratory_optocoupler_report_deliveries.id", sql)
        self.assertIn("FOR UPDATE", sql)

    def test_correction_audit_details_capture_before_after_values_and_review(self):
        details = correction_audit_details(
            report_id=1, complaint_id=2, test_record_id=3,
            previous_values={"measured_value": 12.5, "verdict": "pass"},
            corrected_values={"measured_value": 13.5},
            reason="Verified transcription error", evidence_reference="RAW-LOG-77",
            decision="approved", review_notes="Compared with signed instrument record",
        )
        self.assertEqual(details["previous_values"]["measured_value"], 12.5)
        self.assertEqual(details["corrected_values"]["measured_value"], 13.5)
        self.assertEqual(details["decision"], "approved")
        self.assertEqual(details["review_notes"], "Compared with signed instrument record")
        self.assertEqual(details["evidence_reference"], "RAW-LOG-77")

    def test_correction_requires_source_ids_finite_value_and_reason(self):
        item = CorrectionCreate(
            report_id=1, complaint_id=2, test_record_id=3,
            corrected_measured_value=128.5, reason="Transcription error confirmed from raw instrument log", evidence_reference="RAWLOG-2026-001",
        )
        self.assertEqual(item.corrected_measured_value, 128.5)
        for value in (True, False):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    CorrectionCreate(
                        report_id=1, complaint_id=2, test_record_id=3,
                        corrected_measured_value=value, reason="Invalid numeric result",
                        evidence_reference="RAWLOG-001",
                    )
        with self.assertRaises(ValidationError):
            CorrectionCreate(
                report_id=1, complaint_id=2, test_record_id=3,
                corrected_measured_value=float("nan"), reason="Invalid numeric result", evidence_reference="RAWLOG-001",
            )
        with self.assertRaises(ValidationError):
            CorrectionCreate(
                report_id=1, complaint_id=2, test_record_id=3,
                corrected_measured_value=1.0, reason="   ", evidence_reference="RAWLOG-001",
            )

    def test_correction_review_requires_independent_reviewer(self):
        args = dict(status="pending", requested_by=10, complaint_created_by=11,
                    assigned_to=12, response_reviewed_by=13,
                    report_created_by=15, report_technical_reviewer_id=16,
                    report_approver_id=17)
        for actor in (10, 11, 12, 13, 15, 16, 17):
            with self.assertRaises(HTTPException) as ctx:
                check_correction_review(**args, actor_id=actor)
            self.assertEqual(ctx.exception.status_code, 403)
        check_correction_review(**args, actor_id=14)

    def test_complaint_must_remain_closed_or_response_approved_during_review(self):
        for status in ("response_approved", "response_sent", "closed"):
            check_correction_complaint_status(status)
        for status in ("open", "investigating", "response_pending", "reopened"):
            with self.subTest(status=status):
                with self.assertRaises(HTTPException) as ctx:
                    check_correction_complaint_status(status)
                self.assertEqual(ctx.exception.status_code, 409)

    def test_only_pending_correction_can_be_reviewed(self):
        with self.assertRaises(HTTPException) as ctx:
            check_correction_review(status="approved", requested_by=10,
                complaint_created_by=11, assigned_to=12,
                response_reviewed_by=13, report_created_by=15,
                report_technical_reviewer_id=16, report_approver_id=17,
                actor_id=14)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_review_decision_is_limited(self):
        self.assertEqual(CorrectionReview(decision="approved", notes="Verified original instrument log").decision, "approved")
        with self.assertRaises(ValidationError):
            CorrectionReview(decision="approve", notes="Verified")


    def test_correction_source_requires_matching_report_customer_sample_and_snapshot(self):
        valid = dict(
            complaint_report_id=7, complaint_sample_id=8, complaint_customer_id=9,
            report_id=7, report_sample_id=8, report_customer_id=9,
            record_sample_id=8, record_in_snapshot=True,
        )
        check_correction_source_consistency(**valid)
        for changed in (
            {"complaint_report_id": 70},
            {"complaint_sample_id": 80},
            {"complaint_customer_id": 90},
            {"record_sample_id": 80},
            {"record_in_snapshot": False},
        ):
            with self.subTest(changed=changed):
                with self.assertRaises(HTTPException) as ctx:
                    check_correction_source_consistency(**(valid | changed))
                self.assertEqual(ctx.exception.status_code, 422)

    def test_snapshot_observation_rejects_malformed_nested_data_and_duplicate_ids(self):
        valid = {"customer": {"id": 9}, "observations": [
            {"record_id": 3, "measured_value": 125.0, "verdict": "pass"}
        ]}
        customer_id, row = check_correction_snapshot_observation(valid, 3)
        self.assertEqual(customer_id, 9)
        self.assertEqual(row["measured_value"], 125.0)
        invalid_snapshots = (
            {"customer": [], "observations": []},
            {"customer": {}, "observations": {}},
            {"customer": {}, "observations": [None]},
            {"customer": {}, "observations": [{"record_id": True}]},
            {"customer": {}, "observations": [{"record_id": 3}, {"record_id": 3}]},
            {"customer": {}, "observations": [{"record_id": "3"}]},
        )
        for snapshot in invalid_snapshots:
            with self.subTest(snapshot=snapshot):
                with self.assertRaises(HTTPException) as ctx:
                    check_correction_snapshot_observation(snapshot, 3)
                self.assertEqual(ctx.exception.status_code, 409)

    def test_review_rechecks_saved_original_values_against_report_snapshot(self):
        snapshot = {"measured_value": 125.0, "verdict": "pass"}
        check_correction_snapshot_values(
            previous_values={"measured_value": 125.0, "verdict": "pass"},
            corrected_values={"measured_value": 126.0}, snapshot_row=snapshot,
        )
        with self.assertRaises(HTTPException) as ctx:
            check_correction_snapshot_values(
                previous_values={"measured_value": 124.0, "verdict": "pass"},
                corrected_values={"measured_value": 126.0}, snapshot_row=snapshot,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            check_correction_snapshot_values(
                previous_values={"measured_value": 125.0, "verdict": "pass"},
                corrected_values={"measured_value": 125.0}, snapshot_row=snapshot,
            )
        self.assertEqual(ctx.exception.status_code, 422)
        for value in (float("nan"), float("inf"), True, "126"):
            with self.subTest(value=value):
                with self.assertRaises(HTTPException) as ctx:
                    check_correction_snapshot_values(
                        previous_values={"measured_value": 125.0, "verdict": "pass"},
                        corrected_values={"measured_value": value}, snapshot_row=snapshot,
                    )
                self.assertEqual(ctx.exception.status_code, 409)

    def test_correction_workflow_requires_intact_approved_report_digest(self):
        import hashlib
        import json
        content = {"observations": [{"record_id": 3, "measured_value": 125.0}]}
        canonical = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        content["snapshot_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        self.assertEqual(check_report_snapshot_integrity(content), content["snapshot_sha256"])
        content["observations"][0]["measured_value"] = 126.0
        with self.assertRaises(HTTPException) as ctx:
            check_report_snapshot_integrity(content)
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            check_report_snapshot_integrity({"observations": []})
        self.assertEqual(ctx.exception.status_code, 409)

    def test_legacy_report_without_customer_snapshot_id_remains_checkable(self):
        check_correction_source_consistency(
            complaint_report_id=7, complaint_sample_id=8, complaint_customer_id=9,
            report_id=7, report_sample_id=8, report_customer_id=None,
            record_sample_id=8, record_in_snapshot=True,
        )


class OptocouplerCorrectionOrmGuardTests(unittest.TestCase):
    def _correction(self):
        from datetime import datetime, timezone
        from app.models.optocoupler import LaboratoryOptocouplerDataCorrection
        from sqlalchemy.orm.attributes import set_committed_value

        item = LaboratoryOptocouplerDataCorrection(
            id=91, report_id=7, complaint_id=8, test_record_id=9,
            previous_values={"measured_value": 125.0, "verdict": "pass"},
            corrected_values={"measured_value": 126.0},
            reason="Verified transcription error from original instrument log",
            evidence_reference="RAW-LOG-91", status="pending",
            requested_by=10, requested_at=datetime(2026, 12, 8, tzinfo=timezone.utc),
            reviewed_by=None, reviewed_at=None, review_notes=None,
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        return item

    def test_correction_requires_single_independent_review_decision(self):
        from datetime import datetime, timezone
        from app.models.optocoupler import _guard_data_correction_update

        item = self._correction()
        item.status = "approved"
        item.reviewed_by = 11
        item.reviewed_at = datetime(2026, 12, 9, tzinfo=timezone.utc)
        item.review_notes = "Compared with the signed instrument record"
        _guard_data_correction_update(None, None, item)

        item = self._correction()
        item.status = "approved"
        item.reviewed_by = item.requested_by
        item.reviewed_at = datetime(2026, 12, 9, tzinfo=timezone.utc)
        item.review_notes = "Reviewed"
        with self.assertRaisesRegex(ValueError, "independent reviewer"):
            _guard_data_correction_update(None, None, item)

    def test_correction_source_proposal_and_decision_are_immutable(self):
        from datetime import datetime, timezone
        from app.models.optocoupler import _guard_data_correction_update

        item = self._correction()
        item.reason = "Rewritten after review"
        with self.assertRaisesRegex(ValueError, "source evidence is immutable"):
            _guard_data_correction_update(None, None, item)

        item = self._correction()
        item.status = "approved"
        item.reviewed_by = 11
        item.reviewed_at = datetime(2026, 12, 9, tzinfo=timezone.utc)
        item.review_notes = "Reviewed against source"
        _guard_data_correction_update(None, None, item)
        from sqlalchemy.orm.attributes import set_committed_value
        set_committed_value(item, "status", "approved")
        item.status = "rejected"
        with self.assertRaisesRegex(ValueError, "pending -> approved/rejected"):
            _guard_data_correction_update(None, None, item)

    def test_correction_evidence_cannot_be_deleted(self):
        from app.models.optocoupler import _block_opto_history_delete
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_opto_history_delete(None, None, self._correction())


if __name__ == "__main__":
    unittest.main()

    def test_correction_linked_identifiers_reject_booleans(self):
        base = dict(
            report_id=1, complaint_id=2, test_record_id=3,
            corrected_measured_value=128.5,
            reason="Transcription error confirmed from raw instrument log",
            evidence_reference="RAWLOG-2026-001",
        )
        for field in ("report_id", "complaint_id", "test_record_id"):
            for value in (True, False):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(ValidationError):
                        CorrectionCreate(**(base | {field: value}))
