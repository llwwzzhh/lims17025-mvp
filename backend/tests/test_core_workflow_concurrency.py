"""Concurrency guards for core independent-laboratory workflows."""

import unittest

from sqlalchemy.dialects import postgresql

from app.api.core import (
    _locked_contract_query,
    _locked_document_query,
    _locked_equipment_query,
    _locked_sample_query,
    _locked_sample_retention_plan_query,
    _locked_sample_disposition_query,
    _locked_sample_aliquot_for_sample_query,
    _locked_sample_custody_transfer_query,
    _locked_task_query,
)


class CoreWorkflowRowLockTests(unittest.TestCase):
    def assert_for_update(self, statement, table_name):
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn(table_name, sql)

    def test_contract_review_and_sample_registration_lock_contract(self):
        self.assert_for_update(_locked_contract_query(10), "CONTRACTS")

    def test_sample_lifecycle_transitions_lock_sample(self):
        self.assert_for_update(_locked_sample_query(20), "SAMPLES")

    def test_retention_plan_transition_lock_is_scoped_to_owning_sample(self):
        statement = _locked_sample_retention_plan_query(sample_id=20, plan_id=30)
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("SAMPLE_RETENTION_PLANS", sql)
        self.assertIn("SAMPLE_ID = 20", sql)
        self.assertIn("ID = 30", sql)

    def test_disposition_transition_lock_is_scoped_to_owning_sample(self):
        statement = _locked_sample_disposition_query(sample_id=20, disposition_id=30)
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("SAMPLE_DISPOSITIONS", sql)
        self.assertIn("SAMPLE_ID = 20", sql)
        self.assertIn("ID = 30", sql)

    def test_retention_aliquot_lock_is_scoped_to_owning_sample(self):
        statement = _locked_sample_aliquot_for_sample_query(sample_id=20, aliquot_id=31)
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("SAMPLE_ALIQUOTS", sql)
        self.assertIn("SAMPLE_ID = 20", sql)
        self.assertIn("ID = 31", sql)

    def test_sample_aliquot_approval_lock_is_scoped_to_owning_sample(self):
        statement = _locked_sample_aliquot_for_sample_query(sample_id=20, aliquot_id=21)
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("SAMPLE_ALIQUOTS", sql)
        self.assertIn("SAMPLE_ID = 20", sql)
        self.assertIn("ID = 21", sql)

    def test_custody_confirmation_locks_transfer_row(self):
        self.assert_for_update(_locked_sample_custody_transfer_query(sample_id=20, transfer_id=22), "SAMPLE_CUSTODY_TRANSFERS")

    def test_custody_transfer_lock_is_scoped_to_owning_sample(self):
        statement = _locked_sample_custody_transfer_query(sample_id=20, transfer_id=22)
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("SAMPLE_CUSTODY_TRANSFERS", sql)
        self.assertIn("SAMPLE_ID = 20", sql)
        self.assertIn("ID = 22", sql)

    def test_task_start_locks_task(self):
        self.assert_for_update(_locked_task_query(30), "TEST_TASKS")

    def test_controlled_document_approval_locks_document(self):
        self.assert_for_update(_locked_document_query(40), "CONTROLLED_DOCUMENTS")


    def test_document_version_approval_requires_current_draft_and_independent_reviewer(self):
        from fastapi import HTTPException
        from app.api.core import _validate_document_version_approval

        _validate_document_version_approval(
            document_current_version="2", version="2", version_status="draft",
            created_by=10, actor_id=11,
        )
        cases = [
            ({"document_current_version": "2", "version": "1", "version_status": "draft",
              "created_by": 10, "actor_id": 11}, 409),
            ({"document_current_version": "2", "version": "2", "version_status": "approved",
              "created_by": 10, "actor_id": 11}, 409),
            ({"document_current_version": "2", "version": "2", "version_status": "draft",
              "created_by": 10, "actor_id": 10}, 403),
        ]
        for kwargs, expected_status in cases:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(HTTPException) as ctx:
                    _validate_document_version_approval(**kwargs)
                self.assertEqual(ctx.exception.status_code, expected_status)

    def test_equipment_status_checks_lock_equipment(self):
        self.assert_for_update(_locked_equipment_query(50), "EQUIPMENT")


    def test_task_completion_route_is_registered(self):
        from app.api.core import router
        route = next(
            item for item in router.routes
            if getattr(item, "path", None) == "/api/tasks/{task_id}/complete"
        )
        self.assertIn("POST", route.methods)
        cancel_route = next(
            item for item in router.routes
            if getattr(item, "path", None) == "/api/tasks/{task_id}/cancel"
        )
        self.assertIn("POST", cancel_route.methods)


if __name__ == "__main__":
    unittest.main()
