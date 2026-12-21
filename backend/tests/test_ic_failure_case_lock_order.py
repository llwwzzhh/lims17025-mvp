"""Regression coverage for FA case creation lock ordering."""

import inspect
import unittest

from app.api.semiconductor_quality import create_failure_case


class ICFailureCaseLockOrderTests(unittest.TestCase):
    def test_source_test_run_is_locked_before_parent_lot(self):
        source = inspect.getsource(create_failure_case)
        run_lock = source.index("_locked_failure_test_run_query(")
        lot_lock = source.index("_locked_failure_lot_query(")
        self.assertLess(run_lock, lot_lock)
        self.assertIn("Match test-run workflows", source)
        self.assertIn("program.product_id != product.id", source)
        self.assertIn("Source test run does not match failure case product", source)


if __name__ == "__main__":
    unittest.main()
