"""Regression tests for IC test run and unit result integrity metadata."""

import unittest

from app.models.semiconductor import ICTestResult, ICTestRun


class ICTestRunResultIntegrityTests(unittest.TestCase):
    def test_each_unit_has_one_result_per_run(self):
        unique_constraints = {
            tuple(column.name for column in constraint.columns)
            for constraint in ICTestResult.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("test_run_id", "unit_identifier"), unique_constraints)

    def test_run_counters_and_yield_are_database_constrained(self):
        checks = {
            constraint.name: str(constraint.sqltext)
            for constraint in ICTestRun.__table__.constraints
            if constraint.__class__.__name__ == "CheckConstraint"
        }
        self.assertIn("ck_ic_test_run_counts_nonnegative", checks)
        self.assertIn("ck_ic_test_run_yield_finite_range", checks)
        self.assertIn("pass_quantity + fail_quantity <= tested_quantity", checks["ck_ic_test_run_counts_nonnegative"])
        self.assertIn("yield_percent <= 100", checks["ck_ic_test_run_yield_finite_range"])


if __name__ == "__main__":
    unittest.main()
