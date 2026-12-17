"""Validation tests for independent PT/ILC workflow."""
from datetime import datetime, timedelta, timezone
import pytest
from pydantic import ValidationError
from app.api.laboratory_proficiency_testing import ProgramCreate, SubmissionCreate, SubmissionCorrectionCreate, EvaluationCreate, ProgramClose, ProviderReportCreate, StrategyReviewCreate, _evaluate_en_score, _evaluate_z_score, _ptilc_closure_blockers

def _program(**overrides):
    data = dict(program_code="PT-2026-01", program_type="pt", provider_name="PT provider",
        round_reference="Round 1", product_family="Optocoupler", test_stage="final",
        measurand="Forward voltage", method_reference="WI-ELEC-001 Rev.2",
        planned_at=datetime.now(timezone.utc), due_at=datetime.now(timezone.utc)+timedelta(days=20),
        evaluation_criteria={"z_score_bands":{"satisfactory":2,"warning":3}},
        risk_level="medium",
        participation_rationale="Annual participation covers this critical electrical measurand and validates ongoing technical competence.",
        participation_frequency_months=12,
        interim_monitoring_plan="Use control samples, duplicate measurements and trend review between external comparison rounds.",
        strategy_review_due_at=datetime.now(timezone.utc)+timedelta(days=180),
        notes="Annual external proficiency test participation.")
    data.update(overrides)
    return data

def test_pt_ilc_program_requires_valid_type_dates_and_provider_criteria():
    assert ProgramCreate(**_program()).program_type == "pt"

def test_pt_ilc_program_requires_risk_based_participation_plan():
    valid = ProgramCreate(**_program())
    assert valid.risk_level == "medium"
    assert valid.participation_frequency_months == 12
    with pytest.raises(ValidationError):
        ProgramCreate(**_program(risk_level="critical"))
    with pytest.raises(ValidationError):
        ProgramCreate(**_program(participation_rationale="too short"))
    with pytest.raises(ValidationError):
        ProgramCreate(**_program(participation_frequency_months=0))
    with pytest.raises(ValidationError):
        ProgramCreate(**_program(strategy_review_due_at=datetime.now(timezone.utc)-timedelta(days=1)))

    with pytest.raises(ValidationError): ProgramCreate(**_program(program_type="external"))
    with pytest.raises(ValidationError): ProgramCreate(**_program(due_at=datetime.now(timezone.utc)))
    with pytest.raises(ValidationError): ProgramCreate(**_program(evaluation_criteria={}))
    with pytest.raises(ValidationError): ProgramCreate(**_program(evaluation_criteria={"provider_rule":"use z-score"}))
    with pytest.raises(ValidationError): ProgramCreate(**_program(evaluation_criteria={"z_score_bands":{"satisfactory":3,"warning":2}}))

def test_pt_ilc_submission_requires_archived_evidence_file_reference():
    good = SubmissionCreate(result_value=1.2, result_unit="V",
        evidence_file_id=12, result_note="Provider result submitted.")
    assert good.evidence_file_id == 12
    with pytest.raises(ValidationError):
        SubmissionCreate(result_value=1.2, result_unit="V",
            evidence_file_id=0, result_note="Provider result submitted.")

def test_pt_ilc_evaluation_uses_frozen_program_criteria_not_client_supplied_thresholds():
    item = EvaluationCreate(submission_id=1, assigned_value=1.0, assigned_unit='V', proficiency_sd=0.1)
    assert item.submission_id == 1
    assert not hasattr(item, "provider_criteria")
    with pytest.raises(ValidationError):
        EvaluationCreate(submission_id=1, assigned_value=1.0, assigned_unit='V', proficiency_sd=0.0)


def test_pt_ilc_provider_z_score_bands_and_boundary_values():
    criteria = {"z_score_bands": {"satisfactory": 2.0, "warning": 3.0}}
    assert _evaluate_z_score(12.0, 10.0, 1.0, criteria) == (2.0, "satisfactory")
    assert _evaluate_z_score(12.5, 10.0, 1.0, criteria) == (2.5, "warning")
    assert _evaluate_z_score(13.0, 10.0, 1.0, criteria) == (3.0, "unsatisfactory")
    custom = {"z_score_bands": {"satisfactory": 1.5, "warning": 2.5}}
    assert _evaluate_z_score(12.0, 10.0, 1.0, custom) == (2.0, "warning")

def test_pt_ilc_z_score_rejects_invalid_or_nonfinite_provider_thresholds():
    with pytest.raises(ValueError):
        _evaluate_z_score(1.0, 0.0, 1.0, {"z_score_bands": {"satisfactory": 3, "warning": 2}})
    with pytest.raises(ValueError):
        _evaluate_z_score(float("nan"), 0.0, 1.0, {})
    with pytest.raises(ValueError):
        _evaluate_z_score(1.0, 0.0, float("inf"), {})


from types import SimpleNamespace
from app.api.laboratory_proficiency_testing import _ptilc_evidence_integrity


def _ptilc_row(**kwargs):
    defaults = dict(id=1, program_id=7, submission_id=2, result_value=12.0,
        assigned_value=10.0, proficiency_sd=1.0, score=2.0, outcome="satisfactory",
        provider_criteria={"z_score_bands":{"satisfactory":2.0,"warning":3.0}},
        evaluated_by=20, evidence_sha256="a"*64, event_data={})
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_ptilc_integrity_flags_missing_source_event_and_bad_digest():
    program = SimpleNamespace(id=7, status="submitted")
    submission = _ptilc_row(id=2, evidence_sha256="bad")
    result = _ptilc_evidence_integrity(program, [submission], [], [], [], [])
    codes = {item["code"] for item in result["issues"]}
    assert result["status"] == "attention_required"
    assert "invalid_source_digest" in codes
    assert "submission_event_missing_or_mismatched" in codes
    assert "plan_event_missing" in codes


def test_ptilc_integrity_recalculates_score_and_flags_unreviewed_unsatisfactory_nc():
    program = SimpleNamespace(id=7, status="evaluated",
        evaluation_criteria={"z_score_bands":{"satisfactory":2.0,"warning":3.0}})
    submission = _ptilc_row(id=2, result_value=13.0, evidence_sha256="b"*64)
    evaluation = _ptilc_row(id=3, submission_id=2, result_value=13.0,
        score=2.0, outcome="unsatisfactory", evaluated_by=20)
    events = [
        SimpleNamespace(event_type="planned", event_data={}),
        SimpleNamespace(event_type="result_submitted", event_data={"submission_sha256":"b"*64}),
        SimpleNamespace(event_type="evaluated", event_data={"submission_id":2}),
    ]
    result = _ptilc_evidence_integrity(program, [submission], [evaluation], [], events, [])
    codes = {item["code"] for item in result["issues"]}
    assert result["status"] == "attention_required"
    assert "evaluation_calculation_mismatch" in codes
    assert "unsatisfactory_without_nc" in codes


def test_ptilc_integrity_accepts_consistent_reviewed_and_nc_linked_evidence(monkeypatch):
    program = SimpleNamespace(id=7, status="closed",
        evaluation_criteria={"z_score_bands":{"satisfactory":2.0,"warning":3.0}})
    submission = _ptilc_row(id=2, result_value=13.0, evidence_sha256="c"*64)
    evaluation = _ptilc_row(id=3, submission_id=2, result_value=13.0,
        score=3.0, outcome="unsatisfactory", evaluated_by=20)
    review = SimpleNamespace(evaluation_id=3, reviewed_by=21)
    link = SimpleNamespace(evaluation_id=3, nonconformity_id=99)
    events = [
        SimpleNamespace(event_type="planned", event_data={}),
        SimpleNamespace(event_type="evidence_file_uploaded", event_data={"evidence_file_id":8,"sha256":"c"*64}),
        SimpleNamespace(event_type="result_submitted", event_data={"submission_sha256":"c"*64}),
        SimpleNamespace(event_type="evaluated", event_data={"submission_id":2}),
        SimpleNamespace(event_type="reviewed", event_data={"evaluation_id":3}),
        SimpleNamespace(event_type="closed", event_data={"evaluation_count":1}),
    ]
    from app.api import laboratory_proficiency_testing as ptilc_api
    monkeypatch.setattr(ptilc_api, "_verify_ptilc_evidence_file", lambda item, root: True)
    evidence_file = SimpleNamespace(id=8, program_id=7, sha256="c"*64, file_name="result.csv")
    submission.evidence_file_id = 8
    submission.evidence_filename = "result.csv"
    submission.evidence_reference = "ptilc-evidence:8"
    result = _ptilc_evidence_integrity(program, [submission], [evaluation], [review], events, [link], [evidence_file])
    assert result["status"] == "consistent"
    assert result["issue_count"] == 0


def test_ptilc_integrity_requires_independent_review_even_for_satisfactory_result():
    program = SimpleNamespace(id=7, status="evaluated",
        evaluation_criteria={"z_score_bands":{"satisfactory":2.0,"warning":3.0}})
    submission = _ptilc_row(id=2, result_value=11.0, evidence_sha256="d"*64)
    evaluation = _ptilc_row(id=3, submission_id=2, result_value=11.0,
        score=1.0, outcome="satisfactory", evaluated_by=20)
    events = [
        SimpleNamespace(event_type="planned", event_data={}),
        SimpleNamespace(event_type="result_submitted", event_data={"submission_sha256":"d"*64}),
        SimpleNamespace(event_type="evaluated", event_data={"submission_id":2}),
    ]
    result = _ptilc_evidence_integrity(program, [submission], [evaluation], [], events, [])
    assert "evaluation_without_independent_review" in {item["code"] for item in result["issues"]}


def test_ptilc_archived_file_verification_recomputes_sha256_and_rejects_path_escape(tmp_path):
    import hashlib
    from app.api.laboratory_proficiency_testing import _verify_ptilc_evidence_file
    payload = b"PT/ILC source result evidence"
    (tmp_path / ("a"*32)).write_bytes(payload)
    item = SimpleNamespace(storage_key="a"*32, size_bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
    assert _verify_ptilc_evidence_file(item, tmp_path)
    item.sha256 = "0"*64
    assert not _verify_ptilc_evidence_file(item, tmp_path)
    item.storage_key = "../outside"
    assert not _verify_ptilc_evidence_file(item, tmp_path)


def test_ptilc_closure_requires_substantive_reason():
    assert len(ProgramClose(closure_reason="Round reviewed and all required actions were linked.").closure_reason) >= 20
    with pytest.raises(ValidationError):
        ProgramClose(closure_reason="closed")


def test_ptilc_closure_gate_requires_review_and_nc_for_unsatisfactory_results():
    evaluations = [
        SimpleNamespace(id=1, outcome="satisfactory"),
        SimpleNamespace(id=2, outcome="unsatisfactory"),
    ]
    reviews = [SimpleNamespace(evaluation_id=1)]
    links = []
    result = _ptilc_closure_blockers(evaluations, reviews, links)
    assert result["can_close"] is False
    assert result["unreviewed_evaluation_ids"] == [2]
    assert result["unsatisfactory_without_nc_ids"] == [2]


def test_ptilc_closure_gate_allows_reviewed_results_when_unsatisfactory_is_linked():
    evaluations = [
        SimpleNamespace(id=1, outcome="satisfactory"),
        SimpleNamespace(id=2, outcome="unsatisfactory"),
    ]
    reviews = [SimpleNamespace(evaluation_id=1), SimpleNamespace(evaluation_id=2)]
    links = [SimpleNamespace(evaluation_id=2)]
    result = _ptilc_closure_blockers(evaluations, reviews, links)
    assert result["can_close"] is True
    assert result["unreviewed_evaluation_ids"] == []
    assert result["unsatisfactory_without_nc_ids"] == []


def test_ptilc_correction_requires_finite_result_archived_file_and_reason():
    correction = SubmissionCorrectionCreate(
        result_value=1.25, result_unit="V", evidence_file_id=44,
        result_note="Corrected result from verified retest.", correction_reason="Transcription error found during independent source data review."
    )
    assert correction.evidence_file_id == 44
    with pytest.raises(ValidationError):
        SubmissionCorrectionCreate(
            result_value=1.25, result_unit="V", evidence_file_id=44,
            result_note="Corrected result from verified retest.", correction_reason="wrong"
        )
    with pytest.raises(ValidationError):
        SubmissionCorrectionCreate(
            result_value=float("nan"), result_unit="V", evidence_file_id=44,
            result_note="Corrected result from verified retest.", correction_reason="Transcription error found during independent source data review."
        )


def test_ptilc_integrity_preserves_superseded_result_but_checks_current_correction(monkeypatch):
    from app.api import laboratory_proficiency_testing as ptilc_api
    program = SimpleNamespace(id=7, status="evaluated",
        evaluation_criteria={"z_score_bands":{"satisfactory":2.0,"warning":3.0}})
    original = _ptilc_row(id=2, submission_id=2, result_value=13.0,
        evidence_sha256="a"*64, outcome="unsatisfactory", score=3.0,
        evaluated_by=20, supersedes_submission_id=None, correction_reason=None,
        evidence_file_id=8, evidence_filename="original.csv",
        evidence_reference="ptilc-evidence:8")
    corrected = _ptilc_row(id=3, submission_id=3, result_value=11.0,
        evidence_sha256="b"*64, outcome="satisfactory", score=1.0,
        evaluated_by=22, supersedes_submission_id=2,
        correction_reason="Original transcription error corrected after source review.",
        submitted_by=24, evidence_file_id=9, evidence_filename="corrected.csv",
        evidence_reference="ptilc-evidence:9")
    old_evaluation = _ptilc_row(id=30, submission_id=2, score=3.0,
        outcome="unsatisfactory", evaluated_by=21)
    current_evaluation = _ptilc_row(id=31, submission_id=3, score=1.0,
        outcome="satisfactory", evaluated_by=22)
    reviews = [SimpleNamespace(evaluation_id=31, reviewed_by=23)]
    events = [
        SimpleNamespace(event_type="planned", event_data={}),
        SimpleNamespace(event_type="evidence_file_uploaded", event_data={"evidence_file_id":8,"sha256":"a"*64}),
        SimpleNamespace(event_type="evidence_file_uploaded", event_data={"evidence_file_id":9,"sha256":"b"*64}),
        SimpleNamespace(event_type="result_submitted", event_data={"submission_sha256":"a"*64}),
        SimpleNamespace(event_type="evaluated", event_data={"submission_id":2}),
        SimpleNamespace(event_type="result_corrected", event_data={
            "prior_submission_id":2, "new_submission_id":3, "new_evidence_sha256":"b"*64,
            "correction_reason":"Original transcription error corrected after source review."},
            actor_user_id=24),
        SimpleNamespace(event_type="evaluated", event_data={"submission_id":3}),
        SimpleNamespace(event_type="reviewed", event_data={"evaluation_id":31}),
    ]
    evidence = [
        SimpleNamespace(id=8, program_id=7, sha256="a"*64, file_name="original.csv"),
        SimpleNamespace(id=9, program_id=7, sha256="b"*64, file_name="corrected.csv"),
    ]
    monkeypatch.setattr(ptilc_api, "_verify_ptilc_evidence_file", lambda item, root: True)
    result = _ptilc_evidence_integrity(program, [original, corrected],
        [old_evaluation, current_evaluation], reviews, events, [], evidence)
    assert result["status"] == "consistent"
    assert result["issue_count"] == 0


def test_ptilc_integrity_flags_correction_without_matching_parent_or_event(monkeypatch):
    from app.api import laboratory_proficiency_testing as ptilc_api
    monkeypatch.setattr(ptilc_api, "_verify_ptilc_evidence_file", lambda item, root: True)
    program = SimpleNamespace(id=7, status="submitted",
        evaluation_criteria={"z_score_bands":{"satisfactory":2.0,"warning":3.0}})
    corrected = _ptilc_row(id=3, submission_id=3, evidence_sha256="c"*64,
        supersedes_submission_id=99,
        correction_reason="Correction made after reviewing source result.", evidence_file_id=9,
        evidence_filename="corrected.csv", evidence_reference="ptilc-evidence:9")
    events = [SimpleNamespace(event_type="planned", event_data={})]
    result = _ptilc_evidence_integrity(program, [corrected], [], [], events, [],
        [SimpleNamespace(id=9, program_id=7, sha256="c"*64, file_name="corrected.csv")])
    codes = {item["code"] for item in result["issues"]}
    assert "invalid_submission_root_count" in codes
    assert "invalid_submission_correction_lineage" in codes
    assert "submission_correction_event_missing_or_mismatched" in codes


def test_ptilc_closure_gate_blocks_unreviewed_current_correction_even_if_old_version_was_reviewed():
    evaluations = [SimpleNamespace(id=10, submission_id=2, outcome="satisfactory")]
    reviews = [SimpleNamespace(evaluation_id=10)]
    submissions = [
        SimpleNamespace(id=2, supersedes_submission_id=None),
        SimpleNamespace(id=3, supersedes_submission_id=2),
    ]
    result = _ptilc_closure_blockers(evaluations, reviews, [], submissions)
    assert result["can_close"] is False
    assert result["unevaluated_current_submission_ids"] == [3]


def test_ptilc_closure_gate_allows_closure_only_after_current_version_review():
    evaluations = [SimpleNamespace(id=11, submission_id=3, outcome="satisfactory")]
    reviews = [SimpleNamespace(evaluation_id=11)]
    submissions = [
        SimpleNamespace(id=2, supersedes_submission_id=None),
        SimpleNamespace(id=3, supersedes_submission_id=2),
    ]
    result = _ptilc_closure_blockers(evaluations, reviews, [], submissions)
    assert result["can_close"] is True
    assert result["unevaluated_current_submission_ids"] == []


def test_ptilc_provider_report_registration_requires_reference_issue_date_and_notes():
    valid = ProviderReportCreate(
        evidence_file_id=90, report_reference="PT-Provider-Round-2026",
        issued_at=datetime(2026, 12, 15, tzinfo=timezone.utc),
        notes="Provider's signed final evaluation report received and archived."
    )
    assert valid.evidence_file_id == 90
    with pytest.raises(ValidationError):
        ProviderReportCreate(
            evidence_file_id=90, report_reference="R1",
            issued_at=datetime(2026, 12, 15),
            notes="Provider's signed final evaluation report received and archived."
        )
    with pytest.raises(ValidationError):
        ProviderReportCreate(
            evidence_file_id=90, report_reference="R1",
            issued_at=datetime(2026, 12, 15, tzinfo=timezone.utc), notes="short"
        )


def test_ptilc_integrity_checks_registered_provider_report_archive(monkeypatch):
    from app.api import laboratory_proficiency_testing as ptilc_api
    monkeypatch.setattr(ptilc_api, "_verify_ptilc_evidence_file", lambda item, root: True)
    program = SimpleNamespace(id=7, status="planned")
    evidence = SimpleNamespace(id=90, program_id=7, sha256="e"*64,
        file_name="provider-report.pdf", evidence_type="provider_report")
    events = [
        SimpleNamespace(event_type="planned", event_data={}),
        SimpleNamespace(event_type="evidence_file_uploaded", event_data={
            "evidence_file_id":90, "sha256":"e"*64, "evidence_type":"provider_report"}),
        SimpleNamespace(event_type="provider_report_received", id=92, actor_user_id=30,
            event_data={"evidence_file_id":90, "sha256":"e"*64,
                "report_reference":"PT-ROUND-2026", "issued_at":"2026-12-14T10:00:00+00:00"}),
    ]
    result = _ptilc_evidence_integrity(program, [], [], [], events, [], [evidence])
    assert result["provider_report_count"] == 1
    assert result["status"] == "consistent"


def test_ptilc_integrity_flags_provider_report_file_type_or_digest_mismatch(monkeypatch):
    from app.api import laboratory_proficiency_testing as ptilc_api
    monkeypatch.setattr(ptilc_api, "_verify_ptilc_evidence_file", lambda item, root: True)
    program = SimpleNamespace(id=7, status="planned")
    evidence = SimpleNamespace(id=90, program_id=7, sha256="e"*64,
        file_name="result.csv", evidence_type="result_source")
    events = [
        SimpleNamespace(event_type="planned", event_data={}),
        SimpleNamespace(event_type="evidence_file_uploaded", event_data={
            "evidence_file_id":90, "sha256":"e"*64, "evidence_type":"result_source"}),
        SimpleNamespace(event_type="provider_report_received", id=92, actor_user_id=30,
            event_data={"evidence_file_id":90, "sha256":"f"*64,
                "report_reference":"PT-ROUND-2026", "issued_at":"2026-12-14T10:00:00+00:00"}),
    ]
    result = _ptilc_evidence_integrity(program, [], [], [], events, [], [evidence])
    assert result["status"] == "attention_required"
    assert "provider_report_archive_integrity_failed" in {item["code"] for item in result["issues"]}


def test_ptilc_integrity_flags_provider_report_file_without_receipt_event(monkeypatch):
    from app.api import laboratory_proficiency_testing as ptilc_api
    monkeypatch.setattr(ptilc_api, "_verify_ptilc_evidence_file", lambda item, root: True)
    program = SimpleNamespace(id=7, status="planned")
    evidence = SimpleNamespace(id=91, program_id=7, sha256="f"*64,
        file_name="unregistered-provider-report.pdf", evidence_type="provider_report")
    events = [
        SimpleNamespace(event_type="planned", event_data={}),
        SimpleNamespace(event_type="evidence_file_uploaded", event_data={
            "evidence_file_id":91, "sha256":"f"*64, "evidence_type":"provider_report"}),
    ]
    result = _ptilc_evidence_integrity(program, [], [], [], events, [], [evidence])
    assert "provider_report_not_registered" in {item["code"] for item in result["issues"]}


@pytest.mark.asyncio
async def test_ptilc_correction_endpoint_appends_new_version_without_mutating_original(monkeypatch):
    from types import SimpleNamespace
    from app.api import laboratory_proficiency_testing as ptilc_api
    monkeypatch.setattr(ptilc_api, "_verify_ptilc_evidence_file", lambda item, root: True)

    async def fake_write_audit(*args, **kwargs):
        return None
    monkeypatch.setattr(ptilc_api, "write_audit", fake_write_audit)

    program = SimpleNamespace(id=7, status="evaluated")
    prior = SimpleNamespace(id=10, program_id=7, submitted_by=20, result_unit="V",
        evidence_sha256="a"*64, evidence_filename="original.csv")
    evidence = SimpleNamespace(id=91, program_id=7, evidence_type="correction_source",
        file_name="corrected.csv", sha256="b"*64)

    class FakeDB:
        def __init__(self):
            self.values = iter([program, prior, None, evidence])
            self.added = []
        async def scalar(self, statement):
            return next(self.values)
        def add(self, item):
            self.added.append(item)
        async def flush(self):
            for item in self.added:
                if isinstance(item, ptilc_api.ProficiencyTestingSubmission) and item.id is None:
                    item.id = 11
        async def commit(self):
            return None
        async def refresh(self, item):
            return None
        async def rollback(self):
            return None

    payload = SubmissionCorrectionCreate(
        result_value=1.25, result_unit="V", evidence_file_id=91,
        result_note="Corrected value from verified source result.",
        correction_reason="Original source transcription error identified during independent review."
    )
    db = FakeDB()
    result = await ptilc_api.correct_result(7, 10, payload, SimpleNamespace(id=30), db)
    new_submission = next(item for item in db.added
        if isinstance(item, ptilc_api.ProficiencyTestingSubmission))
    correction_event = next(item for item in db.added
        if isinstance(item, ptilc_api.ProficiencyTestingEvent))
    assert result["id"] == 11
    assert result["supersedes_submission_id"] == 10
    assert result["requires_new_evaluation_and_review"] is True
    assert prior.evidence_sha256 == "a"*64
    assert new_submission.supersedes_submission_id == 10
    assert new_submission.correction_reason == payload.correction_reason
    assert correction_event.event_type == "result_corrected"
    assert correction_event.event_data["new_submission_id"] == 11
    assert program.status == "submitted"

    from fastapi import HTTPException
    mismatched_payload = payload.model_copy(update={"result_unit": "mA"})
    mismatch_db = FakeDB()
    with pytest.raises(HTTPException) as exc:
        await ptilc_api.correct_result(7, 10, mismatched_payload, SimpleNamespace(id=30), mismatch_db)
    assert exc.value.status_code == 422
    assert mismatch_db.added == []


@pytest.mark.asyncio
async def test_ptilc_provider_report_endpoint_registers_verified_report_event(monkeypatch):
    from types import SimpleNamespace
    from app.api import laboratory_proficiency_testing as ptilc_api
    monkeypatch.setattr(ptilc_api, "_verify_ptilc_evidence_file", lambda item, root: True)

    async def fake_write_audit(*args, **kwargs):
        return None
    monkeypatch.setattr(ptilc_api, "write_audit", fake_write_audit)

    program = SimpleNamespace(id=7, status="closed")
    evidence = SimpleNamespace(id=92, program_id=7, evidence_type="provider_report",
        sha256="c"*64, file_name="provider-final-report.pdf")
    class FakeDB:
        def __init__(self):
            self.values = iter([program, evidence])
            self.added = []
        async def scalar(self, statement):
            return next(self.values)
        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: [])
        def add(self, item):
            self.added.append(item)
        async def commit(self):
            return None
        async def refresh(self, item):
            item.id = 45
            item.occurred_at = datetime(2026, 12, 15, tzinfo=timezone.utc)

    payload = ProviderReportCreate(
        evidence_file_id=92, report_reference="PT-ROUND-2026",
        issued_at=datetime(2026, 12, 14, tzinfo=timezone.utc),
        notes="Signed provider evaluation report received and registered."
    )
    db = FakeDB()
    result = await ptilc_api.receive_provider_report(7, payload, SimpleNamespace(id=30), db)
    event = next(item for item in db.added if isinstance(item, ptilc_api.ProficiencyTestingEvent))
    assert result["event_id"] == 45
    assert result["evidence_file_id"] == 92
    assert event.event_type == "provider_report_received"
    assert event.event_data["sha256"] == "c"*64
    assert event.event_data["report_reference"] == "PT-ROUND-2026"


@pytest.mark.asyncio
async def test_ptilc_provider_report_endpoint_rejects_duplicate_registration(monkeypatch):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api import laboratory_proficiency_testing as ptilc_api
    monkeypatch.setattr(ptilc_api, "_verify_ptilc_evidence_file", lambda item, root: True)

    program = SimpleNamespace(id=7, status="closed")
    evidence = SimpleNamespace(id=92, program_id=7, evidence_type="provider_report",
        sha256="c"*64, file_name="provider-final-report.pdf")
    prior_event = SimpleNamespace(event_data={"evidence_file_id":92})
    class FakeDB:
        def __init__(self):
            self.values = iter([program, evidence])
        async def scalar(self, statement):
            return next(self.values)
        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: [prior_event])

    payload = ProviderReportCreate(
        evidence_file_id=92, report_reference="PT-ROUND-2026",
        issued_at=datetime(2026, 12, 14, tzinfo=timezone.utc),
        notes="Signed provider evaluation report received and registered."
    )
    with pytest.raises(HTTPException) as exc:
        await ptilc_api.receive_provider_report(7, payload, SimpleNamespace(id=30), FakeDB())
    assert exc.value.status_code == 409


def test_ptilc_strategy_review_requires_complete_risk_plan_and_future_date():
    valid = StrategyReviewCreate(
        risk_level="high",
        participation_rationale="High impact optocoupler electrical characteristic requires frequent external comparison.",
        participation_frequency_months=6,
        interim_monitoring_plan="Use reference samples, duplicate testing and monthly trend review between PT rounds.",
        strategy_review_due_at=datetime.now(timezone.utc)+timedelta(days=120),
        review_notes="Independent review confirms the participation strategy remains suitable."
    )
    assert valid.risk_level == "high"
    with pytest.raises(ValidationError):
        StrategyReviewCreate(
            risk_level="critical",
            participation_rationale="High impact optocoupler electrical characteristic requires frequent external comparison.",
            participation_frequency_months=6,
            interim_monitoring_plan="Use reference samples, duplicate testing and monthly trend review between PT rounds.",
            strategy_review_due_at=datetime.now(timezone.utc)+timedelta(days=120),
            review_notes="Independent review confirms the participation strategy remains suitable."
        )


def test_ptilc_integrity_accepts_independent_strategy_review_event():
    program = SimpleNamespace(id=7, status="planned", created_by=20,
        risk_level="medium",
        participation_rationale="Critical product characteristic requires external performance comparison.",
        participation_frequency_months=12,
        interim_monitoring_plan="Use control samples, duplicate testing and trend review between PT rounds.",
        strategy_review_due_at=datetime.now(timezone.utc)+timedelta(days=180))
    event = SimpleNamespace(id=51, event_type="strategy_reviewed", actor_user_id=30,
        occurred_at=datetime.now(timezone.utc),
        event_data={"risk_level":"high",
            "participation_rationale":"High impact characteristic requires increased comparison frequency.",
            "participation_frequency_months":6,
            "interim_monitoring_plan":"Use reference samples and monthly trend review between PT rounds.",
            "strategy_review_due_at":(datetime.now(timezone.utc)+timedelta(days=90)).isoformat()})
    result = _ptilc_evidence_integrity(program, [], [], [], [
        SimpleNamespace(event_type="planned", event_data={
            "risk_level":program.risk_level,
            "participation_rationale":program.participation_rationale,
            "participation_frequency_months":program.participation_frequency_months,
            "interim_monitoring_plan":program.interim_monitoring_plan,
            "strategy_review_due_at":program.strategy_review_due_at.isoformat()}), event
    ], [], [])
    assert result["status"] == "consistent"


def test_ptilc_integrity_flags_strategy_review_by_plan_creator():
    program = SimpleNamespace(id=7, status="planned", created_by=20,
        risk_level="medium",
        participation_rationale="Critical product characteristic requires external performance comparison.",
        participation_frequency_months=12,
        interim_monitoring_plan="Use control samples, duplicate testing and trend review between PT rounds.",
        strategy_review_due_at=datetime.now(timezone.utc)+timedelta(days=180))
    event = SimpleNamespace(id=52, event_type="strategy_reviewed", actor_user_id=20,
        occurred_at=datetime.now(timezone.utc),
        event_data={"risk_level":"high",
            "participation_rationale":"High impact characteristic requires increased comparison frequency.",
            "participation_frequency_months":6,
            "interim_monitoring_plan":"Use reference samples and monthly trend review between PT rounds.",
            "strategy_review_due_at":(datetime.now(timezone.utc)+timedelta(days=90)).isoformat()})
    result = _ptilc_evidence_integrity(program, [], [], [], [
        SimpleNamespace(event_type="planned", event_data={
            "risk_level":program.risk_level,
            "participation_rationale":program.participation_rationale,
            "participation_frequency_months":program.participation_frequency_months,
            "interim_monitoring_plan":program.interim_monitoring_plan,
            "strategy_review_due_at":program.strategy_review_due_at.isoformat()}), event
    ], [], [])
    assert "strategy_review_event_invalid" in {item["code"] for item in result["issues"]}


@pytest.mark.asyncio
async def test_ptilc_strategy_review_endpoint_requires_independent_reviewer(monkeypatch):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api import laboratory_proficiency_testing as ptilc_api
    async def fake_write_audit(*args, **kwargs):
        return None
    monkeypatch.setattr(ptilc_api, "write_audit", fake_write_audit)
    program = SimpleNamespace(id=7, created_by=20, planned_at=datetime.now(timezone.utc)-timedelta(days=10))
    class FakeDB:
        def __init__(self):
            self.added=[]
        async def scalar(self, statement):
            return program
        def add(self, item):
            self.added.append(item)
        async def commit(self):
            return None
        async def refresh(self, item):
            item.id=53
            item.occurred_at=datetime.now(timezone.utc)
    payload=StrategyReviewCreate(
        risk_level="medium",
        participation_rationale="This scope requires periodic external comparison to confirm competence.",
        participation_frequency_months=12,
        interim_monitoring_plan="Control samples and repeat measurements monitor performance between rounds.",
        strategy_review_due_at=datetime.now(timezone.utc)+timedelta(days=180),
        review_notes="Independent review confirms current strategy and frequency."
    )
    db=FakeDB()
    result=await ptilc_api.create_strategy_review(7,payload,SimpleNamespace(id=30),db)
    event=next(item for item in db.added if isinstance(item,ptilc_api.ProficiencyTestingEvent))
    assert result["event_id"]==53
    assert event.event_type=="strategy_reviewed"
    assert event.actor_user_id==30
    with pytest.raises(HTTPException) as exc:
        await ptilc_api.create_strategy_review(7,payload,SimpleNamespace(id=20),FakeDB())
    assert exc.value.status_code==409


@pytest.mark.asyncio
async def test_ptilc_dashboard_uses_latest_strategy_review_for_risk_due_indicators():
    from types import SimpleNamespace
    from app.api import laboratory_proficiency_testing as ptilc_api
    now = datetime.now(timezone.utc)
    program = SimpleNamespace(id=7, status="planned", due_at=now+timedelta(days=20),
        risk_level="low", participation_rationale="Initial scope plan documents the need for comparison.",
        participation_frequency_months=24,
        interim_monitoring_plan="Initial plan uses reference samples and trend analysis.",
        strategy_review_due_at=now+timedelta(days=180))
    event = SimpleNamespace(program_id=7, event_data={
        "risk_level":"high",
        "participation_rationale":"High impact measurand needs more frequent external comparison.",
        "participation_frequency_months":6,
        "interim_monitoring_plan":"Reference samples and monthly trend analysis are used between rounds.",
        "strategy_review_due_at":(now+timedelta(days=15)).isoformat()})
    class FakeDB:
        def __init__(self):
            self.results=iter([[program], [], [], [event]])
        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: next(self.results))
    result=await ptilc_api.dashboard(SimpleNamespace(id=20),FakeDB())
    assert result["risk_level_counts"] == {"low":0,"medium":0,"high":1}
    assert result["risk_plan_missing_count"] == 0
    assert result["strategy_review_due_soon_count"] == 1
    assert result["overdue_strategy_review_count"] == 0


def test_ptilc_en_score_uses_combined_expanded_uncertainty_and_provider_bands():
    criteria = {"en_score_bands":{"satisfactory":1.0,"warning":2.0}}
    score, outcome = _evaluate_en_score(102.0, 100.0, 1.2, 1.6, 2.0, criteria)
    assert score == pytest.approx(1.0)
    assert outcome == "satisfactory"
    score, outcome = _evaluate_en_score(103.0, 100.0, 1.2, 1.6, 2.0, criteria)
    assert score == pytest.approx(1.5)
    assert outcome == "warning"
    score, outcome = _evaluate_en_score(104.0, 100.0, 1.2, 1.6, 2.0, criteria)
    assert score == pytest.approx(2.0)
    assert outcome == "unsatisfactory"


def test_ptilc_en_score_rejects_invalid_uncertainty_and_provider_bands():
    criteria = {"en_score_bands":{"satisfactory":1.0,"warning":2.0}}
    with pytest.raises(ValueError):
        _evaluate_en_score(102.0, 100.0, 0, 1.6, 2.0, criteria)
    with pytest.raises(ValueError):
        _evaluate_en_score(102.0, 100.0, 1.2, 1.6, float("nan"), criteria)
    with pytest.raises(ValueError):
        _evaluate_en_score(102.0, 100.0, 1.2, 1.6, 2.0, {"en_score_bands":{"satisfactory":2,"warning":1}})


def test_ptilc_evaluation_schema_requires_method_specific_inputs():
    z = EvaluationCreate(submission_id=1, assigned_value=100, assigned_unit='V', proficiency_sd=2)
    assert z.evaluation_method == "z_score"
    en = EvaluationCreate(submission_id=1, assigned_value=100, assigned_unit='V', evaluation_method="en_score",
        lab_expanded_uncertainty=1.2, provider_expanded_uncertainty=1.6, common_coverage_factor=2)
    assert en.evaluation_method == "en_score"
    with pytest.raises(ValidationError):
        EvaluationCreate(submission_id=1, assigned_value=100, assigned_unit='V', evaluation_method="en_score",
            lab_expanded_uncertainty=1.2, common_coverage_factor=2)
    with pytest.raises(ValidationError):
        EvaluationCreate(submission_id=1, assigned_value=100, assigned_unit='V', evaluation_method="z_score")


def test_ptilc_program_accepts_provider_defined_en_score_bands():
    criteria = {"en_score_bands":{"satisfactory":1.0,"warning":2.0}}
    program = ProgramCreate(**_program(evaluation_criteria=criteria))
    assert program.evaluation_criteria == criteria


@pytest.mark.asyncio
async def test_ptilc_evaluation_endpoint_records_en_score_with_provider_uncertainties(monkeypatch):
    from types import SimpleNamespace
    from app.api import laboratory_proficiency_testing as ptilc_api
    async def fake_write_audit(*args, **kwargs):
        return None
    monkeypatch.setattr(ptilc_api, "write_audit", fake_write_audit)
    criteria = {"en_score_bands":{"satisfactory":1.0,"warning":2.0}}
    program = SimpleNamespace(id=7, status="submitted", evaluation_criteria=criteria)
    submission = SimpleNamespace(id=11, program_id=7, submitted_by=20, result_value=103.0, result_unit='V')
    class FakeDB:
        def __init__(self):
            self.values=iter([program, submission, None, None])
            self.added=[]
        async def scalar(self, statement):
            return next(self.values)
        def add(self, item):
            self.added.append(item)
        async def commit(self):
            return None
        async def refresh(self, item):
            item.id=18
            item.evaluated_at=datetime.now(timezone.utc)
    payload=EvaluationCreate(submission_id=11,assigned_value=100.0,assigned_unit='V',evaluation_method="en_score",
        lab_expanded_uncertainty=1.2,provider_expanded_uncertainty=1.6,common_coverage_factor=2.0)
    db=FakeDB()
    result=await ptilc_api.evaluate_result(7,payload,SimpleNamespace(id=30),db)
    evaluation=next(item for item in db.added if isinstance(item,ptilc_api.ProficiencyTestingEvaluation))
    event=next(item for item in db.added if isinstance(item,ptilc_api.ProficiencyTestingEvent))
    assert result["id"]==18
    assert result["evaluation_method"]=="en_score"
    assert result["score"]==pytest.approx(1.5)
    assert result["outcome"]=="warning"
    assert evaluation.proficiency_sd is None
    assert evaluation.lab_expanded_uncertainty==1.2
    assert event.event_data["evaluation_method"]=="en_score"
    assert program.status=="evaluated"
    program.status="submitted"
    mismatched_payload=payload.model_copy(update={"assigned_unit":"mV"})
    with pytest.raises(ptilc_api.HTTPException) as exc:
        await ptilc_api.evaluate_result(7,mismatched_payload,SimpleNamespace(id=30),FakeDB())
    assert exc.value.status_code==422


def test_ptilc_integrity_recalculates_en_score_from_archived_submission(monkeypatch):
    from app.api import laboratory_proficiency_testing as ptilc_api
    monkeypatch.setattr(ptilc_api, "_verify_ptilc_evidence_file", lambda item, root: True)
    program=SimpleNamespace(id=7,status="evaluated",created_by=20)
    submission=SimpleNamespace(id=10,program_id=7,result_value=103.0,submitted_by=21,
        evidence_file_id=8,evidence_sha256="a"*64,evidence_filename="result.csv",
        evidence_reference="ptilc-evidence:8",supersedes_submission_id=None)
    evidence=SimpleNamespace(id=8,program_id=7,sha256="a"*64,file_name="result.csv",evidence_type="result_source")
    criteria={"en_score_bands":{"satisfactory":1.0,"warning":2.0}}
    program.evaluation_criteria=criteria
    evaluation=SimpleNamespace(id=20,program_id=7,submission_id=10,assigned_value=100.0,
        evaluation_method="en_score",proficiency_sd=None,lab_expanded_uncertainty=1.2,
        provider_expanded_uncertainty=1.6,common_coverage_factor=2.0,score=1.5,
        outcome="warning",provider_criteria=criteria,evaluated_by=30)
    review=SimpleNamespace(evaluation_id=20,reviewed_by=31)
    events=[
        SimpleNamespace(event_type="planned",event_data={}),
        SimpleNamespace(event_type="evidence_file_uploaded",event_data={
            "evidence_file_id":8,"sha256":"a"*64,"evidence_type":"result_source"}),
        SimpleNamespace(event_type="result_submitted",event_data={"submission_sha256":"a"*64}),
        SimpleNamespace(event_type="evaluated",event_data={"submission_id":10,"evaluation_method":"en_score",
            "score":1.5,"lab_expanded_uncertainty":1.2,"provider_expanded_uncertainty":1.6,
            "common_coverage_factor":2.0}),
        SimpleNamespace(event_type="reviewed",event_data={"evaluation_id":20}),
    ]
    result=_ptilc_evidence_integrity(program,[submission],[evaluation],[review],events,[],[evidence])
    assert result["status"]=="consistent"
    assert result["evaluation_count"]==1



def test_ptilc_correction_normalizes_unit_and_rejects_invalid_numeric_values():
    correction = SubmissionCorrectionCreate(
        result_value=3.3,
        result_unit="  mA  ",
        evidence_file_id=4,
        result_note="Corrected value from verified source data.",
        correction_reason="The original transcription was checked against the archived source file and corrected."
    )
    assert correction.result_unit == "mA"
    with pytest.raises(ValidationError):
        SubmissionCorrectionCreate(
            result_value=True,
            result_unit="mA",
            evidence_file_id=4,
            result_note="Corrected value from verified source data.",
            correction_reason="The original transcription was checked against the archived source file and corrected."
        )
    with pytest.raises(ValidationError):
        SubmissionCorrectionCreate(
            result_value=3.3,
            result_unit="   ",
            evidence_file_id=4,
            result_note="Corrected value from verified source data.",
            correction_reason="The original transcription was checked against the archived source file and corrected."
        )
    with pytest.raises(ValidationError):
        SubmissionCorrectionCreate(
            result_value=float("inf"),
            result_unit="mA",
            evidence_file_id=4,
            result_note="Corrected value from verified source data.",
            correction_reason="The original transcription was checked against the archived source file and corrected."
        )



def test_ptilc_rejects_boolean_values_for_submissions_and_evaluations():
    with pytest.raises(ValidationError):
        SubmissionCreate(
            result_value=True,
            result_unit="V",
            evidence_file_id=1,
            result_note="Archived laboratory result for this PT round."
        )
    with pytest.raises(ValidationError):
        EvaluationCreate(
            submission_id=1,
            assigned_value=True,
            assigned_unit="V",
            proficiency_sd=2
        )
    with pytest.raises(ValidationError):
        EvaluationCreate(
            submission_id=1,
            assigned_value=100,
            assigned_unit="V",
            proficiency_sd=True
        )
    with pytest.raises(ValidationError):
        EvaluationCreate(
            submission_id=1,
            assigned_value=100,
            assigned_unit="V",
            evaluation_method="en_score",
            lab_expanded_uncertainty=1.2,
            provider_expanded_uncertainty=True,
            common_coverage_factor=2
        )
    with pytest.raises(ValidationError):
        EvaluationCreate(
            submission_id=1,
            assigned_value=100,
            assigned_unit="V",
            evaluation_method="en_score",
            lab_expanded_uncertainty=1.2,
            provider_expanded_uncertainty=1.6,
            common_coverage_factor=False
        )


from app.api.laboratory_proficiency_testing import PTILCItemCreate, PTILCSampleCreate


def test_ptilc_multiple_measurand_items_support_numeric_and_qualitative_modes():
    numeric = PTILCItemCreate(item_code="VF", measurand="Forward voltage",
        method_reference="WI-ELEC-001 Rev.3", result_type="numeric", result_unit="V",
        evaluation_criteria={"z_score_bands":{"satisfactory":2,"warning":3}})
    assert numeric.result_type == "numeric"
    assert numeric.result_unit == "V"
    qualitative = PTILCItemCreate(item_code="VIS", measurand="Visual appearance",
        method_reference="WI-PKG-003 Rev.1", result_type="qualitative", result_unit=None,
        evaluation_criteria={"qualitative_categories":["pass","fail"],"expected_category":"pass"})
    assert qualitative.result_type == "qualitative"
    assert qualitative.result_unit is None


def test_ptilc_qualitative_item_requires_provider_defined_categories_and_reference():
    with pytest.raises(ValidationError):
        PTILCItemCreate(item_code="VIS", measurand="Visual appearance",
            method_reference="WI-PKG-003 Rev.1", result_type="qualitative",
            evaluation_criteria={"qualitative_categories":["pass","fail"]})
    with pytest.raises(ValidationError):
        PTILCItemCreate(item_code="VIS", measurand="Visual appearance",
            method_reference="WI-PKG-003 Rev.1", result_type="qualitative",
            evaluation_criteria={"qualitative_categories":["pass","fail"],"expected_category":"unknown"})
    with pytest.raises(ValidationError):
        PTILCItemCreate(item_code="VIS", measurand="Visual appearance",
            method_reference="WI-PKG-003 Rev.1", result_type="qualitative", result_unit="V",
            evaluation_criteria={"qualitative_categories":["pass","fail"],"expected_category":"pass"})


def test_ptilc_sample_registration_requires_traceable_identity_and_timezone():
    sample = PTILCSampleCreate(sample_code="SAMPLE-001", product_family="Optocoupler",
        sample_description="Provider supplied reference sample for forward voltage comparison.")
    assert sample.sample_code == "SAMPLE-001"
    with pytest.raises(ValidationError):
        PTILCSampleCreate(sample_code=" ", product_family="Optocoupler",
            sample_description="Provider supplied reference sample for forward voltage comparison.")
    with pytest.raises(ValidationError):
        PTILCSampleCreate(sample_code="SAMPLE-002", product_family="Optocoupler",
            sample_description="Provider supplied reference sample for forward voltage comparison.",
            received_at=datetime(2026, 12, 16))


def test_pt_ilc_program_register_exposes_bounded_pagination():
    from app.api.laboratory_proficiency_testing import router

    route = next(
        route for route in router.routes
        if getattr(route, "path", None) == "/api/laboratory/proficiency-testing/paged"
        and "GET" in getattr(route, "methods", set())
    )
    params = {parameter.name: parameter for parameter in route.dependant.query_params}
    assert {"limit", "offset"} <= set(params)
    assert params["limit"].field_info.ge == 1
    assert params["limit"].field_info.le == 500
    assert params["offset"].field_info.ge == 0
