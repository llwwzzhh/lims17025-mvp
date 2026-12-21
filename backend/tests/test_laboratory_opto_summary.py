import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from app.api.laboratory_opto_summary import build_optocoupler_batch_comparison, build_optocoupler_trends, build_sample_test_summary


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


    def test_trends_keep_units_specifications_and_methods_in_separate_cohorts(self):
        base_time = datetime(2026, 12, 1, tzinfo=timezone.utc)
        records = [
            SimpleNamespace(id=1, parameter_code="CTR", unit="%", specification_revision="A",
                            method_version="M1", measured_at=base_time, unit_identifier="U001",
                            measured_value=120.0, verdict="pass"),
            SimpleNamespace(id=2, parameter_code="CTR", unit="%", specification_revision="A",
                            method_version="M1", measured_at=base_time, unit_identifier="U002",
                            measured_value=140.0, verdict="pass"),
            SimpleNamespace(id=3, parameter_code="CTR", unit="mA", specification_revision="A",
                            method_version="M1", measured_at=base_time, unit_identifier="U003",
                            measured_value=1.4, verdict="pass"),
            SimpleNamespace(id=4, parameter_code="CTR", unit="%", specification_revision="B",
                            method_version="M1", measured_at=base_time, unit_identifier="U004",
                            measured_value=150.0, verdict="fail"),
            SimpleNamespace(id=5, parameter_code="CTR", unit="%", specification_revision="A",
                            method_version="M2", measured_at=base_time, unit_identifier="U005",
                            measured_value=160.0, verdict="pass"),
        ]

        result = build_optocoupler_trends(records)
        self.assertEqual(result["record_count"], 5)
        self.assertEqual(result["cohort_count"], 4)
        cohort = next(item for item in result["cohorts"]
                      if item["unit"] == "%" and item["specification_revision"] == "A"
                      and item["method_version"] == "M1")
        self.assertEqual(cohort["record_count"], 2)
        self.assertEqual(cohort["mean"], 130.0)
        self.assertEqual(cohort["median"], 130.0)
        self.assertAlmostEqual(cohort["standard_deviation"], 14.1421356, places=5)
        self.assertEqual([point["record_id"] for point in cohort["trend_points"]], [1, 2])

    def test_single_measurement_does_not_claim_a_standard_deviation(self):
        record = SimpleNamespace(
            id=1, parameter_code="VF", unit="V", specification_revision="R1",
            method_version="M1", measured_at=None, unit_identifier="U001",
            measured_value=1.2, verdict="pass",
        )
        result = build_optocoupler_trends([record])
        cohort = result["cohorts"][0]
        self.assertIsNone(cohort["standard_deviation"])
        self.assertEqual(cohort["standard_deviation_status"], "insufficient_sample")


    def test_batch_comparison_separates_incompatible_cohorts_and_unassigned_lots(self):
        def row(record_id, sample_id, lot, value, unit="%", spec="R1", method="M1"):
            record = SimpleNamespace(
                id=record_id, parameter_code="CTR", unit=unit,
                specification_revision=spec, method_version=method,
                measured_value=value, verdict="pass" if value >= 100 else "fail",
                unit_identifier=f"U{record_id:03d}",
            )
            sample = SimpleNamespace(
                id=sample_id, lot_number=lot, sample_code=f"S{sample_id:03d}",
            )
            return record, sample

        result = build_optocoupler_batch_comparison([
            row(1, 10, "LOT-A", 120.0),
            row(2, 11, "LOT-A", 140.0),
            row(3, 12, "LOT-B", 90.0),
            row(4, 13, "LOT-B", 110.0, spec="R2"),
            row(5, 14, None, 130.0),
        ])
        self.assertEqual(result["record_count"], 5)
        self.assertEqual(result["cohort_count"], 2)
        compatible = next(item for item in result["cohorts"]
                          if item["specification_revision"] == "R1")
        self.assertEqual(compatible["comparison_status"], "comparable")
        self.assertEqual(compatible["lot_count"], 3)
        lot_a = next(item for item in compatible["lots"] if item["lot_number"] == "LOT-A")
        self.assertEqual(lot_a["record_count"], 2)
        self.assertEqual(lot_a["mean"], 130.0)
        self.assertEqual(lot_a["pass_count"], 2)
        self.assertTrue(any(item["lot_number"] is None for item in compatible["lots"]))

    def test_batch_comparison_marks_single_lot_without_claiming_comparison(self):
        record = SimpleNamespace(
            id=1, parameter_code="VF", unit="V", specification_revision="R1",
            method_version="M1", measured_value=1.2, verdict="pass",
            unit_identifier="U001",
        )
        sample = SimpleNamespace(id=1, lot_number="LOT-1", sample_code="S001")
        result = build_optocoupler_batch_comparison([(record, sample)])
        self.assertEqual(result["cohorts"][0]["comparison_status"], "single_lot")
        self.assertEqual(result["cohorts"][0]["lot_count"], 1)


if __name__ == "__main__":
    unittest.main()
