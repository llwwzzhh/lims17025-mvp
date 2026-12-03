"""Concurrency guards for core independent-laboratory workflows."""

import unittest

from sqlalchemy.dialects import postgresql

from app.api.core import (
    _locked_contract_query,
    _locked_document_query,
    _locked_equipment_query,
    _locked_sample_query,
    _locked_sample_aliquot_query,
    _locked_sample_custody_transfer_query,
    _locked_task_query,
)


class CoreWorkflowRowLockTests(unittest.TestCase):
    def assert_for_update(self, statement, table_name):
        sql = str(statement.compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn(table_name, sql)

    def test_contract_review_and_sample_registration_lock_contract(self):
        self.assert_for_update(_locked_contract_query(10), "CONTRACTS")

    def test_sample_lifecycle_transitions_lock_sample(self):
        self.assert_for_update(_locked_sample_query(20), "SAMPLES")

    def test_sample_aliquot_approval_locks_aliquot_row(self):
        self.assert_for_update(_locked_sample_aliquot_query(21), "SAMPLE_ALIQUOTS")

    def test_custody_confirmation_locks_transfer_row(self):
        self.assert_for_update(_locked_sample_custody_transfer_query(22), "SAMPLE_CUSTODY_TRANSFERS")

    def test_task_start_locks_task(self):
        self.assert_for_update(_locked_task_query(30), "TEST_TASKS")

    def test_controlled_document_approval_locks_document(self):
        self.assert_for_update(_locked_document_query(40), "CONTROLLED_DOCUMENTS")

    def test_equipment_status_checks_lock_equipment(self):
        self.assert_for_update(_locked_equipment_query(50), "EQUIPMENT")


if __name__ == "__main__":
    unittest.main()
