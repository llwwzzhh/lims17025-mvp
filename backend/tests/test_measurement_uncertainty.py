import pytest
from pydantic import ValidationError

from app.schemas_measurement_uncertainty import UncertaintyCreate, UncertaintyReview



def test_uncertainty_audit_details_capture_budget_calculation_and_decision():
    from types import SimpleNamespace
    from app.api.measurement_uncertainty import _uncertainty_audit_details

    item = SimpleNamespace(
        assessment_code="MU-OPTO-010", method_validation_id=4,
        measurand="Isolation voltage", measurement_range="0-5000",
        unit="V", budget_components=[{"source": "calibration", "standard_uncertainty": 2.0}],
        combined_standard_uncertainty=2.0, coverage_factor=2.0,
        expanded_uncertainty=4.0, effective_degrees_of_freedom=50.0,
        confidence_level="approximately 95%", decision_rule="Apply approved guard band.",
    )
    details = _uncertainty_audit_details(
        item, status="approved", conclusion="Budget independently checked."
    )
    assert details["budget_components"][0]["source"] == "calibration"
    assert details["combined_standard_uncertainty"] == 2.0
    assert details["expanded_uncertainty"] == 4.0
    assert details["decision_rule"] == "Apply approved guard band."
    assert details["status"] == "approved"
    assert details["conclusion"] == "Budget independently checked."



def valid_payload():
    return dict(
        assessment_code="MU-OPTO-001",
        method_validation_id=1,
        measurand="Isolation voltage",
        measurement_range="0-5000",
        unit="V",
        budget_components=[
            {"source": "calibration", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 2},
            {"source": "repeatability", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 2.23606797749979},
        ],
        combined_standard_uncertainty=3.0,
        coverage_factor=2.0,
        expanded_uncertainty=6.0,
        confidence_level="approximately 95%",
        decision_rule="Apply the documented guard band decision rule for conformity assessment.",
    )


def test_uncertainty_scope_text_is_trimmed_and_blank_values_rejected():
    payload = valid_payload()
    payload.update({
        "assessment_code": " MU-OPTO-TRIM-001 ",
        "measurand": " Isolation voltage ",
        "measurement_range": " 0-5000 ",
        "unit": " V ",
        "confidence_level": " approximately 95% ",
        "decision_rule": " Apply the documented guard band decision rule for conformity assessment. ",
    })
    item = UncertaintyCreate(**payload)
    assert item.assessment_code == "MU-OPTO-TRIM-001"
    assert item.measurand == "Isolation voltage"
    assert item.measurement_range == "0-5000"
    assert item.unit == "V"
    assert item.confidence_level == "approximately 95%"
    for field in ("assessment_code", "measurand", "measurement_range", "unit", "confidence_level", "decision_rule"):
        with pytest.raises(ValidationError):
            UncertaintyCreate(**{**valid_payload(), field: "   "})


def test_uncertainty_requires_positive_method_validation_identifier():
    with pytest.raises(ValidationError):
        UncertaintyCreate(**{**valid_payload(), "method_validation_id": 0})


def test_budget_component_source_names_are_unique_ignoring_case():
    payload = valid_payload()
    payload["budget_components"][1]["source"] = "Calibration"
    with pytest.raises(ValidationError, match="ignoring case"):
        UncertaintyCreate(**payload)


def test_expanded_uncertainty_must_cover_combined_uncertainty():
    UncertaintyCreate(**valid_payload())
    with pytest.raises(ValidationError):
        UncertaintyCreate(**{**valid_payload(), "expanded_uncertainty": 5.0})



def test_expanded_uncertainty_must_match_coverage_factor_calculation():
    with pytest.raises(ValidationError, match="must equal"):
        UncertaintyCreate(**{**valid_payload(), "expanded_uncertainty": 6.5})


def test_combined_uncertainty_must_match_budget_root_sum_square():
    with pytest.raises(ValidationError, match="root-sum-square"):
        UncertaintyCreate(**{**valid_payload(), "combined_standard_uncertainty": 4.0})


def test_budget_components_require_traceable_fields_and_numeric_values():
    with pytest.raises(ValidationError):
        UncertaintyCreate(**{**valid_payload(), "budget_components": [{"source": "unknown"}]})
    with pytest.raises(ValidationError):
        UncertaintyCreate(**{**valid_payload(), "budget_components": [
            {"source": "calibration", "distribution": "normal", "sensitivity_coefficient": "nan", "standard_uncertainty": 2},
            {"source": "repeatability", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 2.23606797749979},
        ]})


def test_negative_standard_uncertainty_is_rejected():
    with pytest.raises(ValidationError, match="cannot be negative"):
        UncertaintyCreate(**{**valid_payload(), "budget_components": [
            {"source": "calibration", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": -2},
            {"source": "repeatability", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 2.23606797749979},
        ]})


def test_review_requires_independent_review_conclusion_text():
    UncertaintyReview(status="approved", conclusion="Budget and calculation were independently reviewed against the stated method.")


def test_effective_degrees_of_freedom_uses_welch_satterthwaite():
    payload = valid_payload()
    payload["budget_components"][0]["degrees_of_freedom"] = 50
    payload["budget_components"][1]["degrees_of_freedom"] = 20
    assessment = UncertaintyCreate(**payload)
    expected = 3.0 ** 4 / ((2.0 ** 4 / 50.0) + ((2.23606797749979) ** 4 / 20.0))
    assert assessment.effective_degrees_of_freedom == pytest.approx(expected)


def test_effective_degrees_of_freedom_is_none_when_no_finite_component_degrees_are_given():
    assessment = UncertaintyCreate(**valid_payload())
    assert assessment.effective_degrees_of_freedom is None


def test_nonpositive_degrees_of_freedom_is_rejected():
    payload = valid_payload()
    payload["budget_components"][0]["degrees_of_freedom"] = 0
    with pytest.raises(ValidationError, match="Degrees of freedom"):
        UncertaintyCreate(**payload)


def test_rectangular_distribution_conversion_uses_square_root_three():
    payload = valid_payload()
    payload["budget_components"][0].update({
        "distribution": "rectangular",
        "input_value": 2 * (3 ** 0.5),
        "divisor": 3 ** 0.5,
    })
    assessment = UncertaintyCreate(**payload)
    assert assessment.combined_standard_uncertainty == pytest.approx(3.0)


def test_triangular_distribution_requires_correct_divisor():
    payload = valid_payload()
    payload["budget_components"][0].update({
        "distribution": "triangular",
        "input_value": 2 * (6 ** 0.5),
        "divisor": 3 ** 0.5,
    })
    with pytest.raises(ValidationError, match="Divisor does not match"):
        UncertaintyCreate(**payload)


def test_distribution_conversion_requires_both_input_and_divisor():
    payload = valid_payload()
    payload["budget_components"][0]["input_value"] = 2
    with pytest.raises(ValidationError, match="both input_value and divisor"):
        UncertaintyCreate(**payload)


def test_normal_distribution_can_use_documented_coverage_divisor():
    payload = valid_payload()
    payload["budget_components"][0].update({
        "input_value": 4,
        "divisor": 2,
    })
    assessment = UncertaintyCreate(**payload)
    assert assessment.combined_standard_uncertainty == pytest.approx(3.0)


def test_correlated_components_include_covariance_terms():
    payload = valid_payload()
    payload["budget_components"][0]["correlations"] = {"repeatability": 0.5}
    payload["budget_components"][1]["correlations"] = {"calibration": 0.5}
    expected_variance = 2.0 ** 2 + (2.23606797749979) ** 2 + 2 * 0.5 * 2.0 * 2.23606797749979
    payload["combined_standard_uncertainty"] = expected_variance ** 0.5
    payload["expanded_uncertainty"] = payload["combined_standard_uncertainty"] * payload["coverage_factor"]
    assessment = UncertaintyCreate(**payload)
    assert assessment.combined_standard_uncertainty == pytest.approx(expected_variance ** 0.5)
    assert assessment.effective_degrees_of_freedom is None


def test_asymmetric_component_correlations_are_rejected():
    payload = valid_payload()
    payload["budget_components"][0]["correlations"] = {"repeatability": 0.5}
    with pytest.raises(ValidationError, match="symmetrically"):
        UncertaintyCreate(**payload)


def test_unknown_correlation_component_is_rejected():
    payload = valid_payload()
    payload["budget_components"][0]["correlations"] = {"missing-component": 0.2}
    with pytest.raises(ValidationError, match="unknown budget component"):
        UncertaintyCreate(**payload)


def test_correlation_coefficient_outside_range_is_rejected():
    payload = valid_payload()
    payload["budget_components"][0]["correlations"] = {"repeatability": 1.2}
    with pytest.raises(ValidationError, match="between -1 and 1"):
        UncertaintyCreate(**payload)



def test_non_positive_semidefinite_correlation_matrix_is_rejected():
    payload = valid_payload()
    payload["budget_components"] = [
        {"source": "a", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 1,
         "correlations": {"b": 0.9, "c": 0.9}},
        {"source": "b", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 1,
         "correlations": {"a": 0.9, "c": -0.9}},
        {"source": "c", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 1,
         "correlations": {"a": 0.9, "b": -0.9}},
    ]
    payload["combined_standard_uncertainty"] = (4.8) ** 0.5
    payload["expanded_uncertainty"] = payload["combined_standard_uncertainty"] * payload["coverage_factor"]
    with pytest.raises(ValidationError, match="positive semidefinite"):
        UncertaintyCreate(**payload)


def test_positive_semidefinite_singular_correlation_matrix_is_accepted():
    payload = valid_payload()
    payload["budget_components"] = [
        {"source": "a", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 1,
         "correlations": {"b": 1.0}},
        {"source": "b", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 1,
         "correlations": {"a": 1.0}},
    ]
    payload["combined_standard_uncertainty"] = 2.0
    payload["expanded_uncertainty"] = 4.0
    assessment = UncertaintyCreate(**payload)
    assert assessment.combined_standard_uncertainty == pytest.approx(2.0)


def test_effective_degrees_of_freedom_uses_sensitivity_weighted_contributions():
    payload = valid_payload()
    payload["budget_components"] = [
        {"source": "calibration", "distribution": "normal", "sensitivity_coefficient": 2,
         "standard_uncertainty": 1, "degrees_of_freedom": 10},
        {"source": "repeatability", "distribution": "normal", "sensitivity_coefficient": 0.5,
         "standard_uncertainty": 2, "degrees_of_freedom": 20},
    ]
    payload["combined_standard_uncertainty"] = (4.0 + 1.0) ** 0.5
    payload["expanded_uncertainty"] = payload["combined_standard_uncertainty"] * payload["coverage_factor"]
    assessment = UncertaintyCreate(**payload)
    expected = 5.0 ** 2 / (4.0 ** 2 / 10.0 + 1.0 ** 2 / 20.0)
    assert assessment.effective_degrees_of_freedom == pytest.approx(expected)


def test_effective_degrees_of_freedom_ignores_components_with_infinite_df():
    payload = valid_payload()
    payload["budget_components"] = [
        {"source": "calibration", "distribution": "normal", "sensitivity_coefficient": 1,
         "standard_uncertainty": 2, "degrees_of_freedom": 12},
        {"source": "resolution", "distribution": "rectangular", "sensitivity_coefficient": 1,
         "standard_uncertainty": 3},
    ]
    payload["combined_standard_uncertainty"] = (13.0) ** 0.5
    payload["expanded_uncertainty"] = payload["combined_standard_uncertainty"] * payload["coverage_factor"]
    assessment = UncertaintyCreate(**payload)
    expected = 13.0 ** 2 / (2.0 ** 4 / 12.0)
    assert assessment.effective_degrees_of_freedom == pytest.approx(expected)


def test_negative_correlation_reduces_combined_variance():
    payload = valid_payload()
    payload["budget_components"][0]["correlations"] = {"repeatability": -0.5}
    payload["budget_components"][1]["correlations"] = {"calibration": -0.5}
    expected_variance = 2.0 ** 2 + (2.23606797749979) ** 2 - 2 * 0.5 * 2.0 * 2.23606797749979
    payload["combined_standard_uncertainty"] = expected_variance ** 0.5
    payload["expanded_uncertainty"] = payload["combined_standard_uncertainty"] * payload["coverage_factor"]
    assessment = UncertaintyCreate(**payload)
    assert assessment.combined_standard_uncertainty == pytest.approx(expected_variance ** 0.5)


def test_uncertainty_lifecycle_locks_underlying_method_validation():
    from sqlalchemy.dialects import postgresql
    from app.api.measurement_uncertainty import _locked_method_validation_query

    sql = str(_locked_method_validation_query(7).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "method_validations" in sql
    assert "for update" in sql


def test_uncertainty_assessment_code_is_database_unique():
    from app.models.measurement_uncertainty import MeasurementUncertaintyAssessment

    assert MeasurementUncertaintyAssessment.__table__.c.assessment_code.unique is True


def test_uncertainty_requires_current_active_controlled_method_version():
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api.measurement_uncertainty import _validate_current_method_version

    method = SimpleNamespace(method_version="3")
    _validate_current_method_version(
        method=method, document=SimpleNamespace(status="active", current_version="3")
    )
    for document in (
        None,
        SimpleNamespace(status="obsolete", current_version="3"),
        SimpleNamespace(status="active", current_version="4"),
    ):
        with pytest.raises(HTTPException) as ctx:
            _validate_current_method_version(method=method, document=document)
        assert ctx.value.status_code == 409


def test_uncertainty_controlled_method_document_query_uses_row_lock():
    from sqlalchemy.dialects import postgresql
    from app.api.measurement_uncertainty import _locked_method_document_query

    sql = str(_locked_method_document_query(12).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "controlled_documents" in sql
    assert "for update" in sql



def test_uncertainty_budget_is_immutable_except_single_independent_review_transition():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.measurement_uncertainty import (
        MeasurementUncertaintyAssessment,
        _protect_uncertainty_assessment_update,
    )

    item = MeasurementUncertaintyAssessment(
        status="draft", conclusion=None, reviewed_by=None, reviewed_at=None,
        budget_components=[{"source": "calibration"}],
    )
    for name, value in (
        ("status", "draft"), ("conclusion", None),
        ("reviewed_by", None), ("reviewed_at", None),
        ("budget_components", item.budget_components),
    ):
        set_committed_value(item, name, value)
    item.status = "approved"
    item.conclusion = "Independently reviewed against the approved method and budget evidence."
    item.reviewed_by = 22
    item.reviewed_at = datetime.now(timezone.utc)
    _protect_uncertainty_assessment_update(None, None, item)

    item.budget_components = [{"source": "changed"}]
    with pytest.raises(ValueError, match="immutable"):
        _protect_uncertainty_assessment_update(None, None, item)


def test_uncertainty_assessment_cannot_be_deleted():
    from app.models.measurement_uncertainty import (
        MeasurementUncertaintyAssessment,
        _block_uncertainty_assessment_delete,
    )

    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_uncertainty_assessment_delete(
            None, None, MeasurementUncertaintyAssessment()
        )


def test_uncertainty_review_cannot_be_rewritten_or_reopened():
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.measurement_uncertainty import (
        MeasurementUncertaintyAssessment,
        _protect_uncertainty_assessment_update,
    )

    item = MeasurementUncertaintyAssessment(
        status="approved", conclusion="Approved after independent technical review.",
        reviewed_by=22,
    )
    set_committed_value(item, "status", "approved")
    set_committed_value(item, "conclusion", item.conclusion)
    set_committed_value(item, "reviewed_by", 22)
    item.status = "draft"
    with pytest.raises(ValueError, match="immutable"):
        _protect_uncertainty_assessment_update(None, None, item)


def test_uncertainty_budget_rejects_finite_inputs_that_overflow_intermediate_arithmetic():
    payload = valid_payload()
    payload["budget_components"] = [
        {"source": "extreme", "distribution": "normal",
         "sensitivity_coefficient": 1e200, "standard_uncertainty": 1e200},
    ]
    with pytest.raises(ValidationError, match="contribution and variance must remain finite"):
        UncertaintyCreate(**payload)


def test_welch_satterthwaite_rejects_overflowing_fourth_power():
    payload = valid_payload()
    payload["budget_components"] = [
        {"source": "extreme", "distribution": "normal",
         "sensitivity_coefficient": 1e40, "standard_uncertainty": 1e40,
         "degrees_of_freedom": 10},
    ]
    with pytest.raises(ValidationError, match="Welch-Satterthwaite contribution"):
        UncertaintyCreate(**payload)




def test_uncertainty_rejects_boolean_top_level_numeric_inputs():
    for field in (
        "method_validation_id", "combined_standard_uncertainty", "coverage_factor",
        "expanded_uncertainty", "effective_degrees_of_freedom",
    ):
        values = valid_payload()
        values[field] = True
        with pytest.raises(ValidationError):
            UncertaintyCreate(**values)


def test_uncertainty_budget_rejects_boolean_component_numeric_inputs():
    cases = (
        ("sensitivity_coefficient", True),
        ("standard_uncertainty", True),
        ("input_value", True),
        ("divisor", True),
        ("degrees_of_freedom", True),
    )
    for field, value in cases:
        values = valid_payload()
        component = dict(values["budget_components"][0])
        component[field] = value
        if field in {"input_value", "divisor"}:
            component["input_value"] = component.get("input_value", 2)
            component["divisor"] = component.get("divisor", 1)
            component["standard_uncertainty"] = 2
        values["budget_components"] = [component]
        with pytest.raises(ValidationError):
            UncertaintyCreate(**values)


def test_uncertainty_budget_rejects_boolean_correlation_coefficient():
    values = valid_payload()
    values["budget_components"][0]["correlations"] = {"repeatability": True}
    with pytest.raises(ValidationError):
        UncertaintyCreate(**values)


def test_uncertainty_orm_guard_requires_independent_reviewer_and_aware_timestamp():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.measurement_uncertainty import (
        MeasurementUncertaintyAssessment, _protect_uncertainty_assessment_update,
    )

    def reviewed_item(*, reviewer_id, reviewed_at):
        item = MeasurementUncertaintyAssessment(
            status="draft", conclusion=None, created_by=22,
            reviewed_by=None, reviewed_at=None,
        )
        for name in ("status", "conclusion", "created_by", "reviewed_by", "reviewed_at"):
            set_committed_value(item, name, getattr(item, name))
        item.status = "approved"
        item.conclusion = "Independent technical review completed."
        item.reviewed_by = reviewer_id
        item.reviewed_at = reviewed_at
        return item

    valid = reviewed_item(
        reviewer_id=23,
        reviewed_at=datetime(2026, 12, 10, 10, tzinfo=timezone.utc),
    )
    _protect_uncertainty_assessment_update(None, None, valid)

    same_author = reviewed_item(
        reviewer_id=22,
        reviewed_at=datetime(2026, 12, 10, 10, tzinfo=timezone.utc),
    )
    with pytest.raises(ValueError, match="immutable"):
        _protect_uncertainty_assessment_update(None, None, same_author)

    naive_timestamp = reviewed_item(
        reviewer_id=23,
        reviewed_at=datetime(2026, 12, 10, 10),
    )
    with pytest.raises(ValueError, match="immutable"):
        _protect_uncertainty_assessment_update(None, None, naive_timestamp)
