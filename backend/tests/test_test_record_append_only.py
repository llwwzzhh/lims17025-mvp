"""Regression tests for append-only original semiconductor test evidence."""

import unittest

from app.models.optocoupler import (
    ICOptocouplerTestRecord,
    LaboratoryOptocouplerTestRecord,
    _block_test_record_mutation,
)


class TestRecordAppendOnlyTests(unittest.TestCase):
    def test_original_test_record_models_reject_orm_update_and_delete(self):
        for model in (ICOptocouplerTestRecord, LaboratoryOptocouplerTestRecord):
            with self.subTest(model=model.__name__, operation="update"):
                with self.assertRaisesRegex(ValueError, "test evidence is append-only"):
                    _block_test_record_mutation(None, None, model())
            with self.subTest(model=model.__name__, operation="delete"):
                with self.assertRaisesRegex(ValueError, "test evidence is append-only"):
                    _block_test_record_mutation(None, None, model())


if __name__ == "__main__":
    unittest.main()
