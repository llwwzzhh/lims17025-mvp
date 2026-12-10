"""Boolean input guards for IC reliability, electrical, package and FA APIs."""
import pytest
from pydantic import ValidationError

from app.api.semiconductor_quality import (
    ReliabilityStudyCreate, ReliabilityObservationCreate,
    ElectricalMeasurementCreate, PackageInspectionCreate,
    FailureCaseCreate, FailureCaseUpdate, FailureCaseEvidenceCreate,
    PackageInspectionProfileItem,
)


def test_reliability_study_rejects_boolean_ids_quantity_and_duration():
    base = dict(
        study_number="REL-BOOL-01", product_id=1, lot_id=2,
        test_standard="JEDEC", test_type="temperature_cycle", sample_quantity=3,
        stress_conditions={"temperature_c": 125}, planned_duration_hours=100,
        equipment_id=4, method_document_id=5, method_version="A",
    )
    assert ReliabilityStudyCreate(**base).sample_quantity == 3
    for field in ("product_id", "lot_id", "sample_quantity", "equipment_id", "method_document_id", "planned_duration_hours"):
        with pytest.raises(ValidationError):
            ReliabilityStudyCreate(**(base | {field: True}))


def test_reliability_observation_rejects_boolean_time():
    with pytest.raises(ValidationError):
        ReliabilityObservationCreate(observation_time_hours=True, unit_identifier="U1", result="pass")


def test_electrical_measurement_rejects_boolean_ids_and_value():
    base = dict(
        product_id=1, unit_identifier="U1", parameter_code="CTR",
        parameter_name="Current transfer ratio", measured_value=100.0,
        unit="%", specification_revision="R1",
    )
    assert ElectricalMeasurementCreate(**base).measured_value == 100.0
    for field in ("product_id", "lot_id", "equipment_id", "method_document_id", "measured_value"):
        with pytest.raises(ValidationError):
            ElectricalMeasurementCreate(**(base | {field: True}))


def test_package_inspection_rejects_boolean_record_ids():
    base = dict(
        product_id=1, lot_id=2, unit_identifier="U1", package_type="DIP",
        inspection_item="Visual", result="pass", method_document_id=3,
        method_version="A", profile_id=4,
    )
    assert PackageInspectionCreate(**base).profile_id == 4
    for field in ("product_id", "lot_id", "method_document_id", "profile_id", "equipment_id"):
        with pytest.raises(ValidationError):
            PackageInspectionCreate(**(base | {field: True}))


def test_failure_case_and_evidence_reject_boolean_identifiers():
    base = dict(
        case_number="FA-BOOL-01", product_id=1, unit_identifier="U1",
        failure_symptom="Observed bond failure",
    )
    assert FailureCaseCreate(**base).product_id == 1
    for field in ("product_id", "lot_id", "source_test_run_id", "owner_user_id"):
        with pytest.raises(ValidationError):
            FailureCaseCreate(**(base | {field: True}))
    with pytest.raises(ValidationError):
        FailureCaseUpdate(owner_user_id=True)
    with pytest.raises(ValidationError):
        FailureCaseEvidenceCreate(document_version_id=True, description="Controlled evidence")


def test_package_profile_rejects_boolean_criteria_document_id():
    base = dict(
        code="VIS", name="Visual inspection", unit="grade",
        acceptance_criteria={"criterion": "per controlled specification"},
        criteria_document_id=7, criteria_document_version="A",
    )
    assert PackageInspectionProfileItem(**base).criteria_document_id == 7
    with pytest.raises(ValidationError):
        PackageInspectionProfileItem(**(base | {"criteria_document_id": True}))
