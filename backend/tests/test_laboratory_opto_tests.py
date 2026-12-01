import unittest
from pydantic import ValidationError
from app.api.laboratory_opto_tests import LaboratoryOptocouplerTestCreate, _classify_opto_failure


class IndependentLaboratoryOptocouplerTests(unittest.TestCase):
    def base_payload(self, **overrides):
        values = {
            "sample_id": 1, "product_id": 2, "unit_identifier": "U001",
            "parameter_code": "CTR", "measured_value": 125.0, "unit": "%",
            "test_conditions": {"led_forward_current_ma": 10, "collector_emitter_voltage_v": 5, "ambient_temperature_c": 25},
            "equipment_id": 3, "method_document_id": 4, "method_version": "A", "specification_revision": "R1",
        }
        values.update(overrides)
        return values

    def test_ctr_requires_traceable_test_conditions(self):
        payload = LaboratoryOptocouplerTestCreate(**self.base_payload())
        self.assertEqual(payload.parameter_code, "CTR")
        with self.assertRaises(ValidationError):
            LaboratoryOptocouplerTestCreate(**self.base_payload(test_conditions={"led_forward_current_ma": 10}))
        with self.assertRaises(ValidationError):
            LaboratoryOptocouplerTestCreate(**self.base_payload(test_conditions={
                "led_forward_current_ma": float("nan"), "collector_emitter_voltage_v": 5, "ambient_temperature_c": 25,
            }))

    def test_parameter_and_identifiers_are_normalized(self):
        payload = LaboratoryOptocouplerTestCreate(**self.base_payload(parameter_code=" ctr ", unit_identifier=" U001 ", method_version=" A "))
        self.assertEqual(payload.parameter_code, "CTR")
        self.assertEqual(payload.unit_identifier, "U001")
        self.assertEqual(payload.method_version, "A")

    def test_failure_classification_supports_opto_quality_trending(self):
        self.assertEqual(_classify_opto_failure("CTR"), "optical")
        self.assertEqual(_classify_opto_failure("RISE_TIME_MAX"), "optical")
        self.assertEqual(_classify_opto_failure("VCE"), "electrical")
        self.assertEqual(_classify_opto_failure("DARK_CURRENT_MAX"), "electrical")
        self.assertEqual(_classify_opto_failure("VCE"), "electrical")
        self.assertEqual(_classify_opto_failure("ISOLATION_VOLTAGE"), "insulation")
        self.assertEqual(_classify_opto_failure("OPERATING_TEMPERATURE"), "thermal")
        self.assertEqual(_classify_opto_failure("PACKAGE_DIMENSION"), "mechanical")
        self.assertEqual(_classify_opto_failure("VISUAL_APPEARANCE"), "visual")
        self.assertEqual(_classify_opto_failure("CUSTOM_PARAMETER"), "other")

    def test_non_finite_measurement_is_rejected(self):
        with self.assertRaises(ValidationError):
            LaboratoryOptocouplerTestCreate(**self.base_payload(measured_value=float("inf")))


if __name__ == "__main__":
    unittest.main()
