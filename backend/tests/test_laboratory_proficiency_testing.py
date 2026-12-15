"""Validation tests for independent PT/ILC workflow."""
from datetime import datetime, timedelta, timezone
import pytest
from pydantic import ValidationError
from app.api.laboratory_proficiency_testing import ProgramCreate, SubmissionCreate, EvaluationCreate, _evaluate_z_score

def _program(**overrides):
    data = dict(program_code="PT-2026-01", program_type="pt", provider_name="PT provider",
        round_reference="Round 1", product_family="Optocoupler", test_stage="final",
        measurand="Forward voltage", method_reference="WI-ELEC-001 Rev.2",
        planned_at=datetime.now(timezone.utc), due_at=datetime.now(timezone.utc)+timedelta(days=20),
        evaluation_criteria={"z_score_bands":{"satisfactory":2,"warning":3}},
        notes="Annual external proficiency test participation.")
    data.update(overrides)
    return data

def test_pt_ilc_program_requires_valid_type_dates_and_provider_criteria():
    assert ProgramCreate(**_program()).program_type == "pt"
    with pytest.raises(ValidationError): ProgramCreate(**_program(program_type="external"))
    with pytest.raises(ValidationError): ProgramCreate(**_program(due_at=datetime.now(timezone.utc)))
    with pytest.raises(ValidationError): ProgramCreate(**_program(evaluation_criteria={}))
    with pytest.raises(ValidationError): ProgramCreate(**_program(evaluation_criteria={"provider_rule":"use z-score"}))
    with pytest.raises(ValidationError): ProgramCreate(**_program(evaluation_criteria={"z_score_bands":{"satisfactory":3,"warning":2}}))

def test_pt_ilc_submission_requires_sha256_and_finite_result():
    good = SubmissionCreate(result_value=1.2, result_unit="V", evidence_filename="result.csv",
        evidence_sha256="a"*64, evidence_reference="archive://pt/1", result_note="Provider result submitted.")
    assert good.evidence_sha256 == "a"*64
    with pytest.raises(ValidationError):
        SubmissionCreate(result_value=1.2, result_unit="V", evidence_filename="result.csv",
            evidence_sha256="bad", evidence_reference="archive://pt/1", result_note="Provider result submitted.")

def test_pt_ilc_evaluation_uses_frozen_program_criteria_not_client_supplied_thresholds():
    item = EvaluationCreate(submission_id=1, assigned_value=1.0, proficiency_sd=0.1)
    assert item.submission_id == 1
    assert not hasattr(item, "provider_criteria")
    with pytest.raises(ValidationError):
        EvaluationCreate(submission_id=1, assigned_value=1.0, proficiency_sd=0.0)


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
