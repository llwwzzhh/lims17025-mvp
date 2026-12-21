import unittest
import pytest
from datetime import datetime, timedelta, timezone
from pydantic import ValidationError
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.schemas_core import SampleRetentionPlanCreate, _sample_retention_deadline_state
from app.models.core import SampleRetentionPlan, _guard_sample_retention_plan_update
from sqlalchemy.orm.attributes import set_committed_value
from app.api.core import (
    _validate_no_open_test_tasks,
    _validate_whole_sample_retention_eligibility,
    _validate_aliquot_retention_eligibility,
    _validate_no_pending_custody_transfer,
    _validate_no_open_disposition_for_retention,
    _retention_deadline_is_future,
    _locked_sample_aliquot_for_sample_query,
)


class SampleRetentionPlanSchemaTests(unittest.TestCase):
    def test_retention_release_locks_only_the_target_sample_aliquot(self):
        statement = str(_locked_sample_aliquot_for_sample_query(sample_id=5, aliquot_id=9).compile(dialect=postgresql.dialect()))
        self.assertIn("FROM sample_aliquots", statement)
        self.assertIn("sample_aliquots.id =", statement)
        self.assertIn("sample_aliquots.sample_id =", statement)
        self.assertIn("FOR UPDATE", statement.upper())

    def test_pending_custody_transfer_blocks_retention_plan_changes(self):
        _validate_no_pending_custody_transfer(False)
        with self.assertRaises(HTTPException) as context:
            _validate_no_pending_custody_transfer(True)
        self.assertEqual(context.exception.status_code, 409)

    def test_open_disposition_blocks_retention_plan_creation_and_approval(self):
        _validate_no_open_disposition_for_retention(False)
        with self.assertRaises(HTTPException) as context:
            _validate_no_open_disposition_for_retention(True)
        self.assertEqual(context.exception.status_code, 409)

    def test_whole_sample_retention_rejects_unresolved_aliquots_or_reliability_studies(self):
        _validate_whole_sample_retention_eligibility(0, 0)
        with self.assertRaises(HTTPException):
            _validate_whole_sample_retention_eligibility(1, 0)
        with self.assertRaises(HTTPException):
            _validate_whole_sample_retention_eligibility(0, 1)

    def test_aliquot_retention_rejects_an_existing_whole_sample_reservation(self):
        _validate_aliquot_retention_eligibility(False)
        with self.assertRaises(HTTPException):
            _validate_aliquot_retention_eligibility(True)

    def valid(self, **overrides):
        data = {
            "retention_until": datetime.now(timezone.utc) + timedelta(days=30),
            "storage_location": " ESD Cabinet A ",
            "storage_conditions": " 23 C, 40-60% RH, ESD protected ",
            "responsible_user_id": 2,
            "change_reason": " Contractual retention period ",
        }
        data.update(overrides)
        return data



    def test_retention_deadline_state_is_visible_without_automatically_releasing_sample(self):
        now = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(
            _sample_retention_deadline_state(
                status="active",
                retention_until=datetime(2026, 12, 21, 11, 59, tzinfo=timezone.utc),
                now=now,
            ),
            "overdue",
        )
        self.assertEqual(
            _sample_retention_deadline_state(
                status="active",
                retention_until=datetime(2026, 12, 21, 12, 1, tzinfo=timezone(timedelta(hours=8))),
                now=now,
            ),
            "not_due",
        )
        self.assertEqual(
            _sample_retention_deadline_state(
                status="released",
                retention_until=datetime(2026, 12, 1, tzinfo=timezone.utc),
                now=now,
            ),
            "not_active",
        )

    def test_retention_deadline_comparison_normalizes_naive_database_utc(self):
        now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
        self.assertTrue(_retention_deadline_is_future(
            retention_until=datetime(2026, 12, 6, 12, 1),
            now=now,
        ))
        self.assertFalse(_retention_deadline_is_future(
            retention_until=datetime(2026, 12, 6, 12, 0),
            now=now,
        ))
        self.assertFalse(_retention_deadline_is_future(
            retention_until=datetime(2026, 12, 6, 10, 59, tzinfo=timezone(timedelta(hours=-1))),
            now=now,
        ))

    def test_boolean_retention_identifiers_are_rejected(self):
        for field in ("aliquot_id", "responsible_user_id"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                SampleRetentionPlanCreate(**self.valid(**{field: True}))

    def test_retention_deadline_requires_timezone(self):
        with self.assertRaises(ValidationError):
            SampleRetentionPlanCreate(**self.valid(retention_until=datetime.now()))

    def test_retention_location_conditions_and_reason_are_required(self):
        with self.assertRaises(ValidationError):
            SampleRetentionPlanCreate(**self.valid(storage_location="   "))

    def test_retention_fields_are_trimmed(self):
        payload = SampleRetentionPlanCreate(**self.valid())
        self.assertEqual(payload.storage_location, "ESD Cabinet A")
        self.assertEqual(payload.storage_conditions, "23 C, 40-60% RH, ESD protected")
        self.assertEqual(payload.change_reason, "Contractual retention period")




class SampleRetentionDatabaseConstraintTests(unittest.TestCase):
    def test_target_revision_pair_is_database_unique_including_whole_sample(self):
        index = next(
            item for item in SampleRetentionPlan.__table__.indexes
            if item.name == "uq_sample_retention_plan_target_revision"
        )
        self.assertTrue(index.unique)
        self.assertEqual(len(index.expressions), 3)
        self.assertIn("coalesce", str(index.expressions[1]).lower())


    def test_only_one_active_and_draft_plan_per_target(self):
        indexes = {
            item.name: item
            for item in SampleRetentionPlan.__table__.indexes
        }
        for name, predicate in (
            ("uq_sample_retention_plan_active_target", "status IN ('active', 'release_requested')"),
            ("uq_sample_retention_plan_draft_target", "status = 'draft'"),
        ):
            index = indexes[name]
            self.assertTrue(index.unique)
            self.assertEqual(str(index.dialect_options["sqlite"]["where"]), predicate)
            self.assertEqual(str(index.dialect_options["postgresql"]["where"]), predicate)


class SampleRetentionTransitionGuardTests(unittest.TestCase):
    def plan_with_committed_state(self, status, **values):
        plan = SampleRetentionPlan()
        defaults = {
            "status": status,
            "created_by": 10,
            "approved_by": 11,
            "release_requested_by": 12 if status in {"release_requested", "released"} else None,
            "release_requested_at": None,
            "release_request_reason": None,
            "release_request_evidence": None,
            "released_by": None,
            "released_at": None,
            "release_approval_evidence": None,
            "storage_location": "ESD Cabinet A",
        }
        defaults.update(values)
        for field, value in defaults.items():
            set_committed_value(plan, field, value)
        return plan

    def test_release_request_transition_allows_only_request_evidence_fields(self):
        plan = self.plan_with_committed_state("active")
        plan.status = "release_requested"
        plan.release_requested_by = 12
        plan.release_requested_at = datetime.now(timezone.utc)
        plan.release_request_reason = "Retention period expired"
        plan.release_request_evidence = "evidence://release-request"
        _guard_sample_retention_plan_update(None, None, plan)

    def test_release_approval_transition_allows_only_approval_evidence_fields(self):
        plan = self.plan_with_committed_state("release_requested")
        plan.status = "released"
        plan.released_by = 13
        plan.released_at = datetime.now(timezone.utc)
        plan.release_approval_evidence = "evidence://independent-approval"
        _guard_sample_retention_plan_update(None, None, plan)

    def test_release_rejection_restores_active_without_rewriting_request(self):
        plan = self.plan_with_committed_state(
            "release_requested",
            release_requested_by=12,
            release_request_reason="Expired",
            release_request_evidence="evidence://request",
        )
        plan.status = "active"
        _guard_sample_retention_plan_update(None, None, plan)

    def test_release_transition_cannot_rewrite_retention_terms(self):
        plan = self.plan_with_committed_state(
            "release_requested",
            release_requested_by=12,
            release_requested_at=datetime.now(timezone.utc),
            release_request_reason="Retention expired",
            release_request_evidence="evidence://request",
        )
        plan.status = "released"
        plan.released_by = 13
        plan.released_at = datetime.now(timezone.utc)
        plan.release_approval_evidence = "evidence://approval"
        plan.storage_location = "Uncontrolled desk"
        with self.assertRaisesRegex(ValueError, "cannot change"):
            _guard_sample_retention_plan_update(None, None, plan)

    def test_release_metadata_cannot_be_changed_without_status_transition(self):
        plan = self.plan_with_committed_state("active")
        plan.release_request_reason = "Bypass workflow"
        with self.assertRaisesRegex(ValueError, "controlled history fields"):
            _guard_sample_retention_plan_update(None, None, plan)


if __name__ == "__main__":
    unittest.main()


def test_open_ordinary_test_tasks_block_retention_changes():
    assert _validate_no_open_test_tasks(0) is None
    with pytest.raises(HTTPException) as exc:
        _validate_no_open_test_tasks(1)
    assert exc.value.status_code == 409


def test_invalid_open_test_task_count_is_rejected():
    with pytest.raises(HTTPException) as exc:
        _validate_no_open_test_tasks(-1)
    assert exc.value.status_code == 409
