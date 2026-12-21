"""Generic report source-snapshot integrity and traceability tests."""
import hashlib
import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.api.quality import (
    _build_report_source_snapshot,
    _locked_report_source_query,
    _locked_report_method_version_query,
    _latest_technical_review_query,
    _locked_latest_external_submission_query,
    _locked_latest_external_review_query,
    _locked_external_file_query,
    _require_report_source_snapshot,
    _verify_report_source_snapshot,
    _check_data_correction_review,
    _ensure_no_pending_data_corrections,
)
from app.models.core import DocumentVersion, Sample


class GenericReportSnapshotTests(unittest.TestCase):
    def test_report_snapshot_captures_sample_method_equipment_and_raw_data(self):
        now = datetime(2026, 12, 3, 8, 0, tzinfo=timezone.utc)
        task = SimpleNamespace(
            id=1, task_code="T-001", status="reviewed", method_version="M2",
            equipment_id=8, assigned_to=4, created_by=3, completed_at=now,
        )
        sample = SimpleNamespace(
            id=2, sample_code="S-001", model="OPTO-1", manufacturer="Maker",
            lot_number="L-1", serial_number="U-1", quantity=5, receipt_status="accepted",
            condition_on_receipt="intact", current_location="Lab", status="received",
            received_at=now,
        )
        contract = SimpleNamespace(
            id=3, contract_code="C-001", scope="Electrical test", review_status="accepted",
            review_notes="scope confirmed", review_checklist={"method": True},
            reviewed_by=7, reviewed_at=now,
        )
        customer = SimpleNamespace(id=5, customer_code="CUS-1", name="Customer")
        template = SimpleNamespace(
            id=6, template_code="TMP-1", name="Electrical", test_type="electrical",
            method_document_id=9, method_version="M2", parameters={"VF": "V"},
            acceptance_criteria={"VF": {"lower": 1.0, "upper": 1.5}},
        )
        method = SimpleNamespace(id=9, document_code="M-1", title="Electrical Method", status="active", current_version="M2")
        method_version_record = SimpleNamespace(
            id=10, version="M2", status="approved", change_summary="Validated method revision",
            file_reference="methods/M-1-M2.pdf", approved_by=7, approved_at=now, created_at=now,
        )
        equipment = SimpleNamespace(
            id=8, equipment_code="EQ-1", name="Meter", model="DMM", serial_number="SN-1",
            status="available", location="Lab", calibration_due_at=now,
            maintenance_due_at=now,
        )
        raw = SimpleNamespace(
            id=11, record_type="measurement", values={"VF": 1.2},
            source_filename="export.csv", source_sha256="a" * 64, values_sha256="b" * 64, recorded_by=4,
            recorded_at=now,
        )
        correction = SimpleNamespace(
            id=13, raw_data_id=11, previous_values={"VF": 1.1},
            corrected_values={"VF": 1.2}, previous_values_sha256="c" * 64,
            corrected_values_sha256="d" * 64, reason="Verified transcription correction",
            corrected_by=6, corrected_at=now, status="approved", reviewed_by=7,
            reviewed_at=now, review_notes="Independently verified",
        )
        review = SimpleNamespace(
            id=12, stage="technical", decision="accepted", comments="checked",
            reviewer_id=7, reviewed_at=now,
        )
        snapshot = _build_report_source_snapshot(
            generated_at=now, task=task, sample=sample, contract=contract,
            customer=customer, sample_events=[], receipt_inspections=[], custody_transfers=[],
            template=template, method=method, method_version_record=method_version_record, equipment=equipment,
            calibrations=[], checks=[], maintenances=[], raw_records=[raw],
            corrections=[correction], reviews=[review],
        )
        self.assertEqual(snapshot["sample"]["sample_code"], "S-001")
        self.assertEqual(snapshot["method"]["current_version"], "M2")
        self.assertEqual(snapshot["equipment"]["equipment_code"], "EQ-1")
        self.assertEqual(snapshot["raw_data"][0]["source_sha256"], "a" * 64)
        self.assertEqual(snapshot["raw_data"][0]["values_sha256"], "b" * 64)
        self.assertEqual(snapshot["technical_reviews"][0]["decision"], "accepted")
        self.assertEqual(snapshot["data_corrections"][0]["corrected_by"], 6)
        self.assertEqual(snapshot["data_corrections"][0]["previous_values_sha256"], "c" * 64)
        self.assertEqual(snapshot["data_corrections"][0]["corrected_values_sha256"], "d" * 64)

    def test_pending_data_corrections_block_report_lifecycle(self):
        class FakeScalars:
            def all(self):
                return [SimpleNamespace(id=31, status="pending")]
        class FakeDB:
            async def scalars(self, statement):
                return FakeScalars()
        import asyncio
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(_ensure_no_pending_data_corrections(FakeDB(), [11]))
        self.assertEqual(ctx.exception.status_code, 409)

    def test_report_approval_requires_snapshot_to_include_new_approved_corrections(self):
        class FakeScalars:
            def all(self):
                return [SimpleNamespace(id=31, status="approved")]
        class FakeDB:
            async def scalars(self, statement):
                return FakeScalars()
        import asyncio
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(_ensure_no_pending_data_corrections(FakeDB(), [11], set()))
        self.assertEqual(ctx.exception.status_code, 409)

    def test_data_correction_requires_independent_single_review(self):
        _check_data_correction_review(status_value="pending", corrected_by=10, actor_id=11)
        with self.assertRaises(HTTPException) as ctx:
            _check_data_correction_review(status_value="pending", corrected_by=10, actor_id=10)
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(HTTPException) as ctx:
            _check_data_correction_review(status_value="approved", corrected_by=10, actor_id=11)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_snapshot_digest_detects_tampering(self):
        snapshot = {"task": {"id": 1}, "raw_data": [{"id": 2, "values": {"VF": 1.2}}]}
        digest = hashlib.sha256(json.dumps(
            snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
        ).encode("utf-8")).hexdigest()
        self.assertTrue(_verify_report_source_snapshot({
            "source_snapshot": snapshot, "source_snapshot_sha256": digest,
        }))
        snapshot["raw_data"][0]["values"]["VF"] = 9.9
        with self.assertRaises(HTTPException):
            _verify_report_source_snapshot({
                "source_snapshot": snapshot, "source_snapshot_sha256": digest,
            })

    def test_legacy_reports_are_explicitly_identified_as_unverified(self):
        self.assertFalse(_verify_report_source_snapshot({"legacy_content": True}))
        with self.assertRaises(HTTPException):
            _require_report_source_snapshot({"legacy_content": True})

    def test_report_source_rows_are_locked_while_snapshot_is_created(self):
        sql = str(_locked_report_source_query(Sample, 22).compile(
            dialect=postgresql.dialect()
        )).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("SAMPLES", sql)

    def test_exact_method_version_is_locked_for_report_snapshot(self):
        sql = str(_locked_report_method_version_query(9, "M2").compile(
            dialect=postgresql.dialect()
        )).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("DOCUMENT_VERSIONS", sql)
        self.assertIn("DOCUMENT_ID", sql)
        self.assertIn("VERSION", sql)

    def test_latest_technical_review_query_locks_latest_decision_without_filtering_accepted(self):
        sql = str(_latest_technical_review_query(22).compile(
            dialect=postgresql.dialect()
        )).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("WORKFLOW_REVIEWS", sql)
        self.assertIn("ORDER BY", sql)
        self.assertNotIn("DECISION =", sql)



class OutsourcedReportSnapshotLockTests(unittest.TestCase):
    def test_external_submission_review_and_file_are_locked_for_report_snapshot(self):
        queries = (
            _locked_latest_external_submission_query(21),
            _locked_latest_external_review_query(31),
            _locked_external_file_query(41),
        )
        compiled = [str(query.compile(dialect=postgresql.dialect())).upper() for query in queries]
        for sql in compiled:
            self.assertIn("FOR UPDATE", sql)
        self.assertIn("EXTERNAL_TEST_RESULT_SUBMISSIONS", compiled[0])
        self.assertIn("ORDER BY", compiled[0])
        self.assertIn("EXTERNAL_TEST_RESULT_REVIEWS", compiled[1])
        self.assertIn("EXTERNAL_TEST_RESULT_FILES", compiled[2])



def _report_for_model_guard():
    from app.models.quality import Report
    from sqlalchemy.orm.attributes import set_committed_value

    item = Report(
        id=77, report_code="R-077", task_id=8, version=1, status="draft",
        content={"source_snapshot": {"task": {"id": 8}}},
        created_by=10, approved_by=None, approved_at=None,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    return item


def test_report_model_approval_requires_independent_reviewer_and_aware_time():
    from datetime import datetime, timezone
    from app.models.quality import _protect_report_snapshot_update

    valid = _report_for_model_guard()
    valid.status = "approved"
    valid.approved_by = 11
    valid.approved_at = datetime.now(timezone.utc)
    _protect_report_snapshot_update(None, None, valid)

    same_author = _report_for_model_guard()
    same_author.status = "approved"
    same_author.approved_by = 10
    same_author.approved_at = datetime.now(timezone.utc)
    with unittest.TestCase().assertRaisesRegex(ValueError, "immutable"):
        _protect_report_snapshot_update(None, None, same_author)

    naive_time = _report_for_model_guard()
    naive_time.status = "approved"
    naive_time.approved_by = 11
    naive_time.approved_at = datetime(2026, 12, 10, 9, 0)
    with unittest.TestCase().assertRaisesRegex(ValueError, "immutable"):
        _protect_report_snapshot_update(None, None, naive_time)


def test_report_model_approval_rejects_boolean_or_nonpositive_reviewer():
    from datetime import datetime, timezone
    from app.models.quality import _protect_report_snapshot_update

    for reviewer in (True, 0, -1):
        item = _report_for_model_guard()
        item.status = "approved"
        item.approved_by = reviewer
        item.approved_at = datetime.now(timezone.utc)
        with unittest.TestCase().assertRaisesRegex(ValueError, "immutable"):
            _protect_report_snapshot_update(None, None, item)


def test_report_model_delete_is_blocked():
    from app.models.quality import _block_report_delete

    item = _report_for_model_guard()
    with unittest.TestCase().assertRaisesRegex(ValueError, "cannot be deleted"):
        _block_report_delete(None, None, item)



def test_report_supersession_orm_guard_requires_exact_successor_lineage():
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.quality import _protect_report_snapshot_update

    class Result:
        def mappings(self): return self
        def first(self):
            return {
                "report_code": "R-077", "task_id": 8, "version": 2,
                "status": "draft",
                "content": {"source_snapshot_parent_report_id": 77},
            }
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    item = _report_for_model_guard()
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    set_committed_value(item, "status", "approved")
    item.status = "superseded"
    item.superseded_by_report_id = 78
    _protect_report_snapshot_update(None, Connection(), item)

    item = _report_for_model_guard()
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    set_committed_value(item, "status", "approved")
    item.status = "superseded"
    item.superseded_by_report_id = True
    with unittest.TestCase().assertRaisesRegex(ValueError, "immutable"):
        _protect_report_snapshot_update(None, Connection(), item)
