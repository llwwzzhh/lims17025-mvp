"""Input validation tests for semiconductor reliability and FA workflows."""
import unittest

from pydantic import ValidationError

from app.api.semiconductor_quality import (
    ElectricalMeasurementCreate,
    FailureCaseUpdate,
    PackageInspectionCreate,
    ReliabilityObservationCreate,
    ReliabilityStudyCreate,
)


class SemiconductorQualityValidationTests(unittest.TestCase):
    def test_reliability_duration_must_be_finite_and_positive(self):
        base = dict(
            study_number="REL-001", product_id=1, lot_id=1,
            test_standard="controlled standard", test_type="temperature_cycle",
            sample_quantity=3, stress_conditions={"temperature_c": 125},
            planned_duration_hours=100, equipment_id=1,
            method_document_id=1, method_version="A",
        )
        self.assertEqual(ReliabilityStudyCreate(**base).planned_duration_hours, 100)
        with self.assertRaises(ValidationError):
            ReliabilityStudyCreate(**{**base, "stress_conditions": {}})
        with self.assertRaises(ValidationError):
            ReliabilityStudyCreate(**{key: value for key, value in base.items() if key != "equipment_id"})
        for invalid in (0, -1, float("inf"), float("nan")):
            with self.subTest(duration=invalid), self.assertRaises(ValidationError):
                ReliabilityStudyCreate(**{**base, "planned_duration_hours": invalid})

    def test_reliability_observation_rejects_nonfinite_time_and_invalid_result(self):
        with self.assertRaises(ValidationError):
            ReliabilityObservationCreate(observation_time_hours=float("nan"), unit_identifier="U1", result="pass")
        with self.assertRaises(ValidationError):
            ReliabilityObservationCreate(observation_time_hours=24, unit_identifier="U1", result="unknown")

    def test_electrical_measurement_requires_approved_spec_revision_reference(self):
        with self.assertRaises(ValidationError):
            ElectricalMeasurementCreate(
                product_id=1, unit_identifier="U1", parameter_code="CTR",
                parameter_name="Current transfer ratio", measured_value=100,
                unit="%", method_document_id=1, method_version="A",
            )

    def test_package_inspection_rejects_unknown_disposition(self):
        with self.assertRaises(ValidationError):
            PackageInspectionCreate(
                product_id=1, lot_id=1, unit_identifier="U1", package_type="DIP-4",
                inspection_item="visual", result="pass", disposition="ship",
            )

    def test_fa_update_is_partial(self):
        self.assertEqual(FailureCaseUpdate(root_cause="bonding issue").model_dump(exclude_unset=True), {"root_cause": "bonding issue"})


if __name__ == "__main__":
    unittest.main()
