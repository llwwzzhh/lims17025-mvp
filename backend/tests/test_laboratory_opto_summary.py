import unittest
from types import SimpleNamespace

from app.api.laboratory_opto_summary import build_sample_test_summary


class CustomerSampleOptocouplerSummaryTests(unittest.TestCase):
    def record(self, unit, code, value, verdict, lower=100.0, upper=200.0, measurement_unit="%"):
        return SimpleNamespace(
            unit_identifier=unit, parameter_code=code, measured_value=value,
            verdict=verdict, lower_limit=lower, upper_limit=upper, unit=measurement_unit,
        )

    def test_aggregates_parameter_and_sample_counts_without_losing_failures(self):
        result = build_sample_test_summary([
            self.record("U001", "CTR", 125.0, "pass"),
            self.record("U002", "CTR", 95.0, "fail"),
            self.record("U001", "VF", 1.2, "pass", 0.9, 1.5, "V"),
        ])
        self.assertEqual(result["record_count"], 3)
        self.assertEqual(result["unit_count"], 2)
        self.assertEqual(result["pass_count"], 2)
        self.assertEqual(result["fail_count"], 1)
        ctr = next(item for item in result["parameters"] if item["parameter_code"] == "CTR")
        self.assertEqual(ctr["record_count"], 2)
        self.assertEqual(ctr["fail_count"], 1)
        self.assertEqual(ctr["mean"], 110.0)

    def test_empty_sample_returns_zero_counts_and_no_parameters(self):
        self.assertEqual(build_sample_test_summary([]), {
            "record_count": 0, "unit_count": 0, "pass_count": 0,
            "fail_count": 0, "parameters": [],
        })

    def test_mixed_specification_limits_are_not_reported_as_one_limit(self):
        result = build_sample_test_summary([
            self.record("U001", "CTR", 125.0, "pass", 100.0, 200.0),
            self.record("U002", "CTR", 130.0, "pass", 110.0, 210.0),
        ])
        ctr = result["parameters"][0]
        self.assertFalse(ctr["limits_consistent"])
        self.assertIsNone(ctr["lower_limit"])
        self.assertIsNone(ctr["upper_limit"])


if __name__ == "__main__":
    unittest.main()
