"""Unit tests for optocoupler specification input validation."""
import unittest

from pydantic import ValidationError

from app.api.optocoupler import OptocouplerSpecificationCreate, OptocouplerTestCreate, OptocouplerRetestLinkCreate, _csv_safe


class OptocouplerSpecificationValidationTests(unittest.TestCase):
    def test_acceptance_limits_require_unit_and_bound(self):
        with self.assertRaises(ValidationError):
            OptocouplerSpecificationCreate(
                specification_revision="A",
                acceptance_limits={"CTR": {"lower": 50}},
            )

    def test_acceptance_limits_reject_inverted_range(self):
        with self.assertRaises(ValidationError):
            OptocouplerSpecificationCreate(
                specification_revision="A",
                acceptance_limits={"CTR": {"unit": "%", "lower": 80, "upper": 50}},
            )


    def test_acceptance_limits_reject_missing_bounds(self):
        with self.assertRaises(ValidationError):
            OptocouplerSpecificationCreate(
                specification_revision="A",
                acceptance_limits={"CTR": {"unit": "%", "lower": None, "upper": None}},
            )

    def test_acceptance_limits_reject_non_numeric_bounds(self):
        with self.assertRaises(ValidationError):
            OptocouplerSpecificationCreate(
                specification_revision="A",
                acceptance_limits={"CTR": {"unit": "%", "lower": "high"}},
            )

    def test_csv_export_neutralizes_spreadsheet_formulas(self):
        self.assertEqual(_csv_safe("=1+1"), "'=1+1")
        self.assertEqual(_csv_safe("@SUM(A1:A2)"), "'@SUM(A1:A2)")
        self.assertEqual(_csv_safe("U001"), "U001")

    def test_csv_export_keeps_negative_numeric_text_safe(self):
        self.assertEqual(_csv_safe("-1.25"), "'-1.25")

    def test_valid_ctr_specification(self):
        spec = OptocouplerSpecificationCreate(
            specification_revision="A",
            ctr_min_percent=50,
            ctr_max_percent=600,
            acceptance_limits={"CTR": {"unit": "%", "lower": 50, "upper": 600}},
        )
        self.assertEqual(spec.acceptance_limits["CTR"]["unit"], "%")

    def test_ctr_requires_explicit_test_conditions(self):
        with self.assertRaises(ValidationError):
            OptocouplerTestCreate(
                product_id=1, lot_id=1, unit_identifier="U001",
                parameter_code="CTR", measured_value=100, unit="%",
                method_document_id=1, method_version="1.0",
                specification_revision="A",
            )

    def test_ctr_accepts_complete_numeric_test_conditions(self):
        record = OptocouplerTestCreate(
            product_id=1, lot_id=1, unit_identifier="U001",
            parameter_code="CTR", measured_value=100, unit="%",
            method_document_id=1, method_version="1.0",
            specification_revision="A",
            test_conditions={
                "led_forward_current_ma": 10,
                "collector_emitter_voltage_v": 5,
                "ambient_temperature_c": 25,
            },
        )
        self.assertEqual(record.test_conditions["led_forward_current_ma"], 10)

    def test_ctr_rejects_non_numeric_test_conditions(self):
        with self.assertRaises(ValidationError):
            OptocouplerTestCreate(
                product_id=1, lot_id=1, unit_identifier="U001",
                parameter_code="CTR", measured_value=100, unit="%",
                method_document_id=1, method_version="1.0",
                specification_revision="A",
                test_conditions={
                    "led_forward_current_ma": "10mA",
                    "collector_emitter_voltage_v": 5,
                    "ambient_temperature_c": 25,
                },
            )

    def test_retest_link_requires_reason(self):
        with self.assertRaises(ValidationError):
            OptocouplerRetestLinkCreate(retest_test_record_id=12, reason="  ")

    def test_retest_link_requires_valid_record_id_and_reason(self):
        link = OptocouplerRetestLinkCreate(
            retest_test_record_id=12,
            reason="Repeat measurement after fixture inspection",
        )
        self.assertEqual(link.retest_test_record_id, 12)
        self.assertIn("fixture inspection", link.reason)

    def test_test_record_requires_specification_revision(self):
        with self.assertRaises(ValidationError):
            OptocouplerTestCreate(
                product_id=1,
                lot_id=1,
                unit_identifier="U001",
                parameter_code="CTR",
                measured_value=100,
                unit="%",
                method_document_id=1,
                method_version="1.0",
            )


if __name__ == "__main__":
    unittest.main()
