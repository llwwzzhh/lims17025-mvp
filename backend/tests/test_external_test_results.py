import pytest
import hashlib
from pathlib import Path
from datetime import date, datetime, timezone, timedelta
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.api.external_test_results import is_external_report_number_conflict, validate_current_provider_evaluation, validate_external_result_file_for_review, validate_external_result_hash, validate_external_result_review, classify_external_task_deadline, validate_external_result_nonconformity_task, validate_external_report_upload, validate_external_result_nc_creation, verify_external_report_file_integrity, normalize_external_report_filename
from app.api.quality import _validate_external_report_ready, _validate_external_submission_task_provider, _build_external_provider_evaluation_snapshot
from app.api.external_test_results import _locked_external_result_task_query, _locked_external_result_submission_query, is_nonconformity_code_conflict, verify_external_result_submission_file, _validate_external_result_calibration_impact_scope, _external_delivery_alert_tasks_query


def test_external_result_task_is_blocked_by_pending_calibration_impact():
    assessment = type("Assessment", (), {
        "id": 51, "calibration_id": 14, "candidate_task_ids": [22],
        "status": "pending", "disposition": None, "reviewed_by": None,
        "reviewed_at": None, "evidence_reference": "calibration issue review",
    })()
    with pytest.raises(HTTPException) as exc:
        _validate_external_result_calibration_impact_scope(task_id=22, assessments=[assessment])
    assert exc.value.status_code == 409
    assert "51" in exc.value.detail


def test_external_result_task_requires_no_impact_disposition_to_proceed():
    assessment = type("Assessment", (), {
        "id": 52, "calibration_id": 15, "candidate_task_ids": [23],
        "status": "reviewed", "disposition": "retest_required", "reviewed_by": 8,
        "reviewed_at": datetime.now(timezone.utc), "evidence_reference": "retest required",
    })()
    with pytest.raises(HTTPException) as exc:
        _validate_external_result_calibration_impact_scope(task_id=23, assessments=[assessment])
    assert exc.value.status_code == 409


def test_external_result_task_accepts_reviewed_no_impact_and_returns_audit_evidence():
    assessment = type("Assessment", (), {
        "id": 53, "calibration_id": 16, "candidate_task_ids": [24],
        "status": "reviewed", "disposition": "no_impact", "reviewed_by": 9,
        "reviewed_at": datetime(2026, 12, 7, tzinfo=timezone.utc),
        "evidence_reference": "independent review evidence",
    })()
    evidence = _validate_external_result_calibration_impact_scope(task_id=24, assessments=[assessment])
    assert evidence[0]["assessment_id"] == 53
    assert evidence[0]["disposition"] == "no_impact"
    assert evidence[0]["reviewed_by"] == 9


def test_unrelated_external_task_is_not_blocked_by_other_equipment_assessment():
    assessment = type("Assessment", (), {
        "id": 54, "calibration_id": 17, "candidate_task_ids": [25],
        "status": "pending", "disposition": None, "reviewed_by": None,
        "reviewed_at": None, "evidence_reference": "pending",
    })()
    assert _validate_external_result_calibration_impact_scope(task_id=26, assessments=[assessment]) == []


def test_external_result_hash_requires_sha256_hex():
    digest = "a" * 64
    assert validate_external_result_hash(digest.upper()) == digest
    for value in ("", "a" * 63, "g" * 64, "a" * 65):
        with pytest.raises(HTTPException) as exc:
            validate_external_result_hash(value)
        assert exc.value.status_code == 422


def test_external_result_review_requires_independent_reviewer_and_decision():
    validate_external_result_review(
        received_by=10, reviewer_id=11, decision="accepted", review_notes="Verified report and raw evidence"
    )
    with pytest.raises(HTTPException) as exc:
        validate_external_result_review(
            received_by=10, reviewer_id=10, decision="accepted", review_notes="Reviewed"
        )
    assert exc.value.status_code == 403
    with pytest.raises(HTTPException) as exc:
        validate_external_result_review(
            received_by=10, reviewer_id=11, decision="pending", review_notes="Reviewed"
        )
    assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        validate_external_result_review(
            received_by=10, reviewer_id=11, decision="rejected", review_notes=" "
        )
    assert exc.value.status_code == 422

def test_outsourced_report_requires_approved_current_provider_and_accepted_external_report():
    _validate_external_report_ready(
        provider_id=None,
    )
    _validate_external_report_ready(
        provider_id=7, provider_status="approved", evaluation_result="acceptable",
        next_review_date=date(2027, 1, 1),
        submission_exists=True, review_decision="accepted", file_attached=True,
        file_integrity_valid=True, today=date(2026, 12, 3),
    )
    invalid = [
        {"provider_status": "suspended", "evaluation_result": "acceptable", "submission_exists": True, "review_decision": "accepted"},
        {"provider_status": "approved", "evaluation_result": "unacceptable", "submission_exists": True, "review_decision": "accepted"},
        {"provider_status": "approved", "evaluation_result": "acceptable", "submission_exists": False, "review_decision": None},
        {"provider_status": "approved", "evaluation_result": "acceptable", "submission_exists": True, "review_decision": "rejected", "next_review_date": date(2027, 1, 1)},
        {"provider_status": "approved", "evaluation_result": "acceptable", "submission_exists": True, "review_decision": "accepted", "file_attached": True, "file_integrity_valid": True, "next_review_date": None},
        {"provider_status": "approved", "evaluation_result": "acceptable", "next_review_date": date(2027, 1, 1), "submission_exists": True, "review_decision": "accepted", "file_attached": True, "file_integrity_valid": False},
    ]
    for values in invalid:
        with pytest.raises(HTTPException) as exc:
            _validate_external_report_ready(provider_id=7, **values)
        assert exc.value.status_code == 409



def test_external_task_delivery_deadline_alert_classification():
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    assert classify_external_task_deadline(due_at=None, now=now) == "missing_deadline"
    assert classify_external_task_deadline(due_at=now - timedelta(hours=1), now=now) == "overdue"
    assert classify_external_task_deadline(due_at=now + timedelta(days=2), now=now) == "due_soon"
    assert classify_external_task_deadline(due_at=now + timedelta(days=30), now=now) is None
    assert classify_external_task_deadline(due_at=datetime(2026, 12, 4, 11, 0), now=now) == "overdue"



def test_external_result_nonconformity_must_belong_to_same_task():
    validate_external_result_nonconformity_task(submission_task_id=12, nonconformity_task_id=12)
    for task_id in (None, 13):
        with pytest.raises(HTTPException) as exc:
            validate_external_result_nonconformity_task(submission_task_id=12, nonconformity_task_id=task_id)
        assert exc.value.status_code == 409



def test_external_report_upload_requires_matching_server_sha256_and_safe_file_type():
    digest = "b" * 64
    assert validate_external_report_upload(
        file_name="supplier-report.pdf", size_bytes=1024,
        actual_sha256=digest, expected_sha256=digest.upper(),
    ) == "supplier-report.pdf"
    for values, expected_status in [
        ({"file_name": "../report.exe", "size_bytes": 12, "actual_sha256": digest, "expected_sha256": digest}, 415),
        ({"file_name": "report.pdf", "size_bytes": 0, "actual_sha256": digest, "expected_sha256": digest}, 422),
        ({"file_name": "report.pdf", "size_bytes": 12, "actual_sha256": "c" * 64, "expected_sha256": digest}, 409),
    ]:
        with pytest.raises(HTTPException) as exc:
            validate_external_report_upload(**values)
        assert exc.value.status_code == expected_status


def test_outsourced_report_cannot_be_created_without_uploaded_binary():
    with pytest.raises(HTTPException) as exc:
        _validate_external_report_ready(
            provider_id=7, provider_status="approved", evaluation_result="acceptable",
            next_review_date=date(2027, 1, 1), submission_exists=True,
            review_decision="accepted", file_attached=False, today=date(2026, 12, 4),
        )
    assert exc.value.status_code == 409



def test_external_provider_nc_requires_rejected_independent_report_review():
    validate_external_result_nc_creation(
        review_decision="rejected", risk_level="medium",
        risk_assessment=None, due_at=None,
    )
    for decision in (None, "accepted"):
        with pytest.raises(HTTPException) as exc:
            validate_external_result_nc_creation(
                review_decision=decision, risk_level="medium",
                risk_assessment=None, due_at=None,
            )
        assert exc.value.status_code == 409


def test_high_risk_external_provider_nc_requires_due_date_and_risk_assessment():
    for risk, assessment, due_at in [
        ("high", None, datetime.now(timezone.utc) + timedelta(days=5)),
        ("critical", "supplier quality concern", None),
        ("high", "supplier quality concern", None),
    ]:
        with pytest.raises(HTTPException) as exc:
            validate_external_result_nc_creation(
                review_decision="rejected", risk_level=risk,
                risk_assessment=assessment, due_at=due_at,
            )
        assert exc.value.status_code == 422
    with pytest.raises(HTTPException) as exc:
        validate_external_result_nc_creation(
            review_decision="medium", risk_level="low",
            risk_assessment=None, due_at=datetime(2026, 12, 10),
        )
    assert exc.value.status_code == 409



def test_archived_external_report_integrity_is_streamed_and_checks_size(tmp_path):
    content = (b"laboratory report evidence\n" * 100000)
    path = tmp_path / "report.pdf"
    path.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()

    assert verify_external_report_file_integrity(
        path, expected_sha256=digest, expected_size=len(content)
    )
    assert not verify_external_report_file_integrity(
        path, expected_sha256=digest, expected_size=len(content) + 1
    )

    path.write_bytes(content + b"tampered")
    assert not verify_external_report_file_integrity(
        path, expected_sha256=digest, expected_size=len(content) + len(b"tampered")
    )



def test_missing_archived_external_report_is_an_integrity_failure(tmp_path):
    missing_path = tmp_path / "missing-report.pdf"
    assert not verify_external_report_file_integrity(
        missing_path, expected_sha256="a" * 64, expected_size=100
    )


def test_external_report_filename_normalizes_windows_and_unix_paths():
    assert normalize_external_report_filename(r"C:\supplier\reports\result.pdf") == "result.pdf"
    assert normalize_external_report_filename("/supplier/reports/result.pdf") == "result.pdf"
    assert normalize_external_report_filename("result.pdf") == "result.pdf"
    assert normalize_external_report_filename("../result.pdf") == "result.pdf"



def test_current_external_provider_evaluation_requires_acceptable_result_and_review_date():
    validate_current_provider_evaluation(
        result="acceptable", next_review_date=date(2026, 12, 4), today=date(2026, 12, 4)
    )
    for result, review_date in [
        ("conditional", date(2027, 1, 1)),
        ("unacceptable", date(2027, 1, 1)),
        ("acceptable", None),
        ("acceptable", date(2026, 12, 3)),
    ]:
        with pytest.raises(HTTPException) as exc:
            validate_current_provider_evaluation(
                result=result, next_review_date=review_date, today=date(2026, 12, 4)
            )
        assert exc.value.status_code == 409



def test_external_result_review_requires_verified_archived_file():
    with pytest.raises(HTTPException) as missing:
        validate_external_result_file_for_review(file_attached=False)
    assert missing.value.status_code == 409

    with pytest.raises(HTTPException) as corrupted:
        validate_external_result_file_for_review(file_attached=True, file_integrity_valid=False)
    assert corrupted.value.status_code == 409

    validate_external_result_file_for_review(file_attached=True, file_integrity_valid=True)



def test_duplicate_external_report_number_conflict_is_classified_as_http_conflict():
    from sqlalchemy.exc import IntegrityError

    assert is_external_report_number_conflict(
        IntegrityError("insert", {}, Exception('duplicate key violates unique constraint "uq_external_result_task_report"'))
    )
    assert is_external_report_number_conflict(
        IntegrityError("insert", {}, Exception("UNIQUE constraint failed: external_test_result_submissions.task_id, external_test_result_submissions.report_number"))
    )
    assert not is_external_report_number_conflict(
        IntegrityError("insert", {}, Exception("foreign key constraint failed"))
    )



def test_outsourced_report_submission_must_match_current_task_provider():
    _validate_external_submission_task_provider(
        task_id=21, assigned_provider_id=8,
        submission_task_id=21, submission_provider_id=8,
    )
    for values in (
        {"task_id": 21, "assigned_provider_id": 9, "submission_task_id": 21, "submission_provider_id": 8},
        {"task_id": 21, "assigned_provider_id": 8, "submission_task_id": 22, "submission_provider_id": 8},
    ):
        with pytest.raises(HTTPException) as exc:
            _validate_external_submission_task_provider(**values)
        assert exc.value.status_code == 409



def test_external_provider_nonconformity_workflow_uses_task_then_submission_row_locks():
    task_sql = str(_locked_external_result_task_query(21).compile(
        dialect=postgresql.dialect()
    )).upper()
    submission_sql = str(_locked_external_result_submission_query(31).compile(
        dialect=postgresql.dialect()
    )).upper()
    assert "FOR UPDATE" in task_sql
    assert "TEST_TASKS" in task_sql
    assert "FOR UPDATE" in submission_sql
    assert "EXTERNAL_TEST_RESULT_SUBMISSIONS" in submission_sql



def test_duplicate_provider_nonconformity_code_conflict_is_classified():
    from sqlalchemy.exc import IntegrityError

    assert is_nonconformity_code_conflict(
        IntegrityError("insert", {}, Exception('duplicate key violates unique constraint "ix_nonconformities_nc_code"'))
    )
    assert is_nonconformity_code_conflict(
        IntegrityError("insert", {}, Exception("UNIQUE constraint failed: nonconformities.nc_code"))
    )
    assert not is_nonconformity_code_conflict(
        IntegrityError("insert", {}, Exception("foreign key constraint failed"))
    )



def test_final_report_external_provider_evaluation_snapshot_preserves_approval_evidence():
    from types import SimpleNamespace
    from datetime import date

    evaluation = SimpleNamespace(
        id=77, result="acceptable", evaluation_date=datetime(2026, 12, 4, tzinfo=timezone.utc),
        next_review_date=date(2027, 6, 4), evaluated_by=12,
        criteria_summary="Scope and competence reviewed",
        evidence_reference="provider-audit-2026",
    )
    snapshot = _build_external_provider_evaluation_snapshot(evaluation)
    assert snapshot == {
        "evaluation_id": 77,
        "result": "acceptable",
        "evaluation_date": evaluation.evaluation_date,
        "next_review_date": date(2027, 6, 4),
        "evaluated_by": 12,
        "criteria_summary": "Scope and competence reviewed",
        "evidence_reference": "provider-audit-2026",
    }
    with pytest.raises(HTTPException) as exc:
        _build_external_provider_evaluation_snapshot(None)
    assert exc.value.status_code == 409



def test_submission_archive_verification_binds_file_to_immutable_metadata(tmp_path):
    from types import SimpleNamespace

    root = tmp_path / "external-results"
    root.mkdir()
    content = b"verified supplier report bytes"
    digest = hashlib.sha256(content).hexdigest()
    (root / "stored-report").write_bytes(content)
    submission = SimpleNamespace(file_sha256=digest, file_name="supplier-report.pdf")
    file_item = SimpleNamespace(
        storage_key="stored-report", sha256=digest,
        file_name="supplier-report.pdf", size_bytes=len(content),
    )
    assert verify_external_result_submission_file(
        submission=submission, file_item=file_item, storage_root=root
    )
    (root / "stored-report").write_bytes(b"tampered supplier report bytes")
    assert not verify_external_result_submission_file(
        submission=submission, file_item=file_item, storage_root=root
    )
    (root / "stored-report").write_bytes(content)
    file_item.file_name = "different-report.pdf"
    assert not verify_external_result_submission_file(
        submission=submission, file_item=file_item, storage_root=root
    )
    file_item.file_name = "supplier-report.pdf"
    file_item.storage_key = "../outside-report"
    assert not verify_external_result_submission_file(
        submission=submission, file_item=file_item, storage_root=root
    )
    assert not verify_external_result_submission_file(
        submission=submission, file_item=None, storage_root=root
    )
    submission.file_sha256 = "not-a-sha256"
    assert not verify_external_result_submission_file(
        submission=submission, file_item=file_item, storage_root=root
    )



def test_external_result_nc_link_audit_captures_report_and_nc_provenance():
    from types import SimpleNamespace
    from app.api.external_test_results import _external_result_nonconformity_link_audit_details

    linked_at = datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc)
    link = SimpleNamespace(
        id=91, rationale="Supplier report confirms out-of-limit leakage current",
        linked_by=44, linked_at=linked_at,
    )
    submission = SimpleNamespace(
        id=31, report_number="SUP-2026-081", file_sha256="a" * 64,
        provider_id=8, task_id=21,
    )
    nc = SimpleNamespace(id=72, nc_code="NC-2026-009", title="Leakage current above limit")
    details = _external_result_nonconformity_link_audit_details(
        link=link, submission=submission, nonconformity=nc,
    )
    assert details == {
        "link_id": 91,
        "submission_id": 31,
        "report_number": "SUP-2026-081",
        "report_sha256": "a" * 64,
        "provider_id": 8,
        "task_id": 21,
        "nonconformity_id": 72,
        "nonconformity_code": "NC-2026-009",
        "nonconformity_title": "Leakage current above limit",
        "rationale": "Supplier report confirms out-of-limit leakage current",
        "linked_by": 44,
        "linked_at": linked_at.isoformat(),
    }



@pytest.mark.parametrize("model_name", [
    "ExternalTestResultSubmission",
    "ExternalTestResultReview",
    "ExternalTaskDeliveryDeadlineEvent",
    "ExternalTestResultNonconformityLink",
    "ExternalTestResultFile",
])
def test_external_result_evidence_records_are_append_only_at_orm_level(model_name):
    from app.models import external_test_results as models

    model = getattr(models, model_name)
    from sqlalchemy import event

    assert event.contains(model, "before_update", models._immutable_external_result)
    assert event.contains(model, "before_delete", models._immutable_external_result)
    with pytest.raises(ValueError, match="append-only"):
        models._immutable_external_result(None, None, object())

def test_external_report_schema_rejects_naive_report_date_and_deadline():
    from pydantic import ValidationError
    from app.api.external_test_results import ExternalTestResultCreate, ExternalTaskDeadlineUpdate

    with pytest.raises(ValidationError):
        ExternalTestResultCreate(
            report_number="R-1", report_date=datetime(2026, 12, 9),
            archive_reference="archive/ref", file_name="report.pdf",
            file_sha256="a" * 64, result_summary="Verified outsourced report",
        )
    with pytest.raises(ValidationError):
        ExternalTaskDeadlineUpdate(
            due_at=datetime.now() + timedelta(days=2),
            reason="Supplier confirmed revised delivery date",
        )
    with pytest.raises(ValidationError):
        ExternalTestResultCreate(
            report_number="R-FUTURE",
            report_date=datetime.now(timezone.utc) + timedelta(days=1),
            archive_reference="archive/ref", file_name="report.pdf",
            file_sha256="a" * 64, result_summary="Verified outsourced report",
        )


def test_external_provider_nonconformity_due_date_must_be_timezone_aware_and_future():
    future = datetime.now(timezone.utc) + timedelta(days=2)
    validate_external_result_nc_creation(
        review_decision="rejected", risk_level="high",
        risk_assessment="Supplier quality risk documented", due_at=future,
    )
    for due_at in (datetime.now() + timedelta(days=2), datetime.now(timezone.utc) - timedelta(seconds=1)):
        with pytest.raises(HTTPException) as exc:
            validate_external_result_nc_creation(
                review_decision="rejected", risk_level="high",
                risk_assessment="Supplier quality risk documented", due_at=due_at,
            )
        assert exc.value.status_code == 422




def test_external_submission_orm_insert_matches_assigned_task_and_verified_metadata():
    from types import SimpleNamespace
    from app.models.external_test_results import _validate_external_submission_insert

    class Result:
        def mappings(self): return self
        def first(self): return {"status": "in_progress", "external_provider_id": 8}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        task_id=21, provider_id=8, received_by=4, report_number="SUP-2026-001",
        report_date=datetime(2026, 12, 10, tzinfo=timezone.utc),
        archive_reference="supplier/archive/001", file_name="supplier-report.pdf",
        file_sha256="A" * 64, result_summary="Supplier report records optocoupler test results.",
        received_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_external_submission_insert(None, Connection(), item)
    assert item.file_sha256 == "a" * 64
    for field, value in (
        ("task_id", True), ("provider_id", 9), ("file_sha256", "bad"),
        ("report_date", datetime(2026, 12, 10)),
    ):
        with pytest.raises(ValueError):
            _validate_external_submission_insert(
                None, Connection(), SimpleNamespace(**{**base, field: value})
            )


def test_external_review_orm_insert_requires_independent_reviewer_and_notes():
    from types import SimpleNamespace
    from app.models.external_test_results import _validate_external_review_insert

    class Result:
        def mappings(self): return self
        def first(self): return {"received_by": 10, "file_id": 55}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        submission_id=31, decision="accepted",
        review_notes="Report and archived evidence independently verified.",
        reviewed_by=11, reviewed_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    _validate_external_review_insert(None, Connection(), SimpleNamespace(**base))
    with pytest.raises(ValueError, match="independent"):
        _validate_external_review_insert(
            None, Connection(), SimpleNamespace(**{**base, "reviewed_by": 10})
        )
    with pytest.raises(ValueError, match="decision"):
        _validate_external_review_insert(
            None, Connection(), SimpleNamespace(**{**base, "decision": "pending"})
        )


def test_external_deadline_event_orm_insert_matches_previous_task_deadline():
    from types import SimpleNamespace
    from app.models.external_test_results import _validate_external_deadline_event_insert

    previous = datetime(2026, 12, 10, tzinfo=timezone.utc)
    class Result:
        def mappings(self): return self
        def first(self):
            return {"status": "in_progress", "external_provider_id": 8, "external_due_at": previous}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        task_id=21, previous_due_at=previous,
        new_due_at=datetime(2026, 12, 15, tzinfo=timezone.utc),
        change_reason="Supplier confirmed a revised delivery schedule.",
        changed_by=4, changed_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    _validate_external_deadline_event_insert(None, Connection(), SimpleNamespace(**base))
    with pytest.raises(ValueError, match="previous value"):
        _validate_external_deadline_event_insert(
            None, Connection(), SimpleNamespace(**{**base, "previous_due_at": None})
        )


def test_external_nc_link_orm_insert_requires_same_task_provenance():
    from types import SimpleNamespace
    from app.models.external_test_results import _validate_external_nc_link_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    base = dict(
        submission_id=31, nonconformity_id=72,
        rationale="Supplier report confirms the out-of-limit measurement.",
        linked_by=9, linked_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    _validate_external_nc_link_insert(
        None, Connection([{"task_id": 21}, {"task_id": 21}]), SimpleNamespace(**base)
    )
    with pytest.raises(ValueError, match="same test task"):
        _validate_external_nc_link_insert(
            None, Connection([{"task_id": 21}, {"task_id": 22}]), SimpleNamespace(**base)
        )


def test_external_file_orm_insert_binds_storage_and_digest_to_submission():
    from types import SimpleNamespace
    from app.models.external_test_results import _validate_external_result_file_insert

    class Result:
        def mappings(self): return self
        def first(self):
            return {"file_name": "supplier-report.pdf", "file_sha256": "b" * 64}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        submission_id=31, storage_key="a" * 32,
        file_name="supplier-report.pdf", content_type="application/pdf",
        size_bytes=1234, sha256="B" * 64, uploaded_by=9,
        uploaded_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_external_result_file_insert(None, Connection(), item)
    assert item.sha256 == "b" * 64
    for field, value in (
        ("storage_key", "../escape"), ("size_bytes", True),
        ("file_name", "../supplier-report.pdf"), ("sha256", "bad"),
        ("file_name", "different.pdf"),
    ):
        with pytest.raises(ValueError):
            _validate_external_result_file_insert(
                None, Connection(), SimpleNamespace(**{**base, field: value})
            )



def test_external_result_review_orm_insert_requires_archived_original_file():
    from types import SimpleNamespace
    from app.models.external_test_results import _validate_external_review_insert

    class Result:
        def mappings(self): return self
        def first(self): return {"received_by": 10, "file_id": None}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    item = SimpleNamespace(
        submission_id=31, decision="accepted",
        review_notes="Report reviewed independently.",
        reviewed_by=11, reviewed_at=datetime.now(timezone.utc),
    )
    with pytest.raises(ValueError, match="archived report file"):
        _validate_external_review_insert(None, Connection(), item)



def test_external_delivery_alert_query_has_no_silent_history_cap_and_stable_order():
    sql = str(_external_delivery_alert_tasks_query().compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
    )).upper()
    assert "EXTERNAL_PROVIDER_ID IS NOT NULL" in sql
    assert "PLANNED" in sql and "IN_PROGRESS" in sql
    assert "ORDER BY TEST_TASKS.ID DESC" in sql
    assert "LIMIT" not in sql
    assert "OFFSET" not in sql
