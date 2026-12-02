"""Validation tests for personnel competence records."""
import unittest
from datetime import datetime, timedelta, timezone
from pydantic import ValidationError
from app.schemas_personnel import CompetenceAssessmentCreate

class PersonnelCompetenceSchemaTests(unittest.TestCase):
    def payload(self, **changes):
        values = {
            "user_id": 12, "test_type": "final", "method_code": "OPTO-FINAL-01",
            "assessment_type": "practical", "outcome": "competent",
            "assessment_notes": "按受控作业指导书完成实操考核，关键步骤及判定结果均符合要求。",
            "evidence_reference": "TRN-2026-001",
            "assessed_at": datetime.now(timezone.utc) - timedelta(days=1),
            "review_due_at": datetime.now(timezone.utc) + timedelta(days=365),
        }
        values.update(changes)
        return values

    def test_requires_traceable_evidence_and_notes(self):
        with self.assertRaises(ValidationError):
            CompetenceAssessmentCreate(**self.payload(assessment_notes="不充分"))
        with self.assertRaises(ValidationError):
            CompetenceAssessmentCreate(**self.payload(evidence_reference="x"))

    def test_rejects_future_assessment_time(self):
        with self.assertRaises(ValidationError):
            CompetenceAssessmentCreate(**self.payload(assessed_at=datetime.now(timezone.utc) + timedelta(days=1)))

    def test_rejects_review_due_before_assessment(self):
        assessed = datetime.now(timezone.utc) - timedelta(days=2)
        with self.assertRaises(ValidationError):
            CompetenceAssessmentCreate(**self.payload(assessed_at=assessed, review_due_at=assessed - timedelta(days=1)))

if __name__ == "__main__":
    unittest.main()


def test_personnel_authorization_user_references_restrict_deletion():
    from app.models.personnel import PersonnelAuthorization
    foreign_keys = [
        constraint for constraint in PersonnelAuthorization.__table__.foreign_key_constraints
        if constraint.referred_table.name == "users"
    ]
    assert {tuple(constraint.column_keys) for constraint in foreign_keys} == {("user_id",), ("authorized_by",)}
    assert all(constraint.ondelete == "RESTRICT" for constraint in foreign_keys)

def test_latest_competence_query_locks_the_assessment_row():
    from sqlalchemy.dialects import postgresql
    from app.api.personnel import _latest_competence_assessment_query

    statement = _latest_competence_assessment_query(
        user_id=12, test_type="final", method_code="OPTO-FINAL-01"
    )
    compiled = str(statement.compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE" in compiled
    assert "personnel_competence_assessments.user_id" in compiled
    assert "personnel_competence_assessments.test_type" in compiled
    assert "personnel_competence_assessments.method_code" in compiled


def test_active_authorization_overlap_query_locks_existing_authorizations():
    from sqlalchemy.dialects import postgresql
    from app.api.personnel import _overlapping_active_authorization_query

    statement = _overlapping_active_authorization_query(
        user_id=12, test_type="final", method_code="OPTO-FINAL-01",
        valid_from=datetime.now(timezone.utc), valid_until=None,
    )
    compiled = str(statement.compile(dialect=postgresql.dialect())).lower()
    assert "for update" in compiled
    assert "personnel_authorizations.user_id" in compiled
    assert "personnel_authorizations.test_type" in compiled
    assert "personnel_authorizations.method_code" in compiled
    assert "personnel_authorizations.valid_until is null" in compiled
