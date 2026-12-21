"""Validation tests for personnel competence records."""
import unittest
import pytest
from datetime import datetime, timedelta, timezone
from pydantic import ValidationError
from app.schemas_personnel import AuthorizationCreate, CompetenceAssessmentCreate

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

    def test_competence_assessment_rejects_boolean_user_id(self):
        with self.assertRaises(ValidationError):
            CompetenceAssessmentCreate(**self.payload(user_id=True))

    def test_authorization_rejects_boolean_user_id(self):
        with self.assertRaises(ValidationError):
            AuthorizationCreate(
                user_id=True, test_type="final", method_code="OPTO-FINAL-01",
                scope_description="Optocoupler final testing",
                valid_from=datetime.now(timezone.utc),
            )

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
    compiled = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
    assert "for update" in compiled
    assert "personnel_authorizations.user_id" in compiled
    assert "personnel_authorizations.test_type" in compiled
    assert "personnel_authorizations.method_code" in compiled
    assert "personnel_authorizations.valid_until is null" in compiled


def test_current_authorization_query_locks_and_orders_effective_records_deterministically():
    from sqlalchemy.dialects import postgresql
    from app.api.personnel import _current_authorizations_query

    statement = _current_authorizations_query(
        user_id=12, test_type="final", method_code="OPTO-FINAL-01",
        at=datetime.now(timezone.utc),
    )
    compiled = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
    assert "for update" in compiled
    assert "personnel_authorizations.valid_from <=" in compiled
    assert "personnel_authorizations.valid_until >" in compiled
    assert "personnel_authorizations.valid_until >=" not in compiled
    assert "order by personnel_authorizations.valid_from desc, personnel_authorizations.id desc" in compiled


def test_personnel_authorization_and_competence_inputs_reject_blank_scope_and_invalid_user_ids():
    from app.schemas_personnel import AuthorizationCreate, CompetenceAssessmentCreate

    now = datetime.now(timezone.utc)
    base = {
        "user_id": 12, "test_type": " final ", "method_code": " OPTO-FINAL-01 ",
        "scope_description": " 光耦最终测试受控项目 ", "valid_from": now,
        "evidence_reference": "  AUTH-001.pdf  ",
    }
    normalized = AuthorizationCreate(**base)
    assert normalized.test_type == "final"
    assert normalized.method_code == "OPTO-FINAL-01"
    assert normalized.scope_description == "光耦最终测试受控项目"
    assert normalized.evidence_reference == "AUTH-001.pdf"
    for field, value in (("user_id", 0), ("test_type", "  "), ("method_code", "  "), ("scope_description", "  ")):
        with unittest.TestCase().assertRaises(ValidationError):
            AuthorizationCreate(**{**base, field: value})

    assessment = {
        "user_id": 12, "test_type": " final ", "method_code": " OPTO-FINAL-01 ",
        "assessment_type": "witness", "outcome": "competent",
        "assessment_notes": " 已完成现场见证并核对原始检测记录，确认人员具备独立操作资格。 ",
        "evidence_reference": " WITNESS-001.pdf ", "assessed_at": now,
    }
    normalized_assessment = CompetenceAssessmentCreate(**assessment)
    assert normalized_assessment.test_type == "final"
    assert normalized_assessment.evidence_reference == "WITNESS-001.pdf"
    assert normalized_assessment.assessment_notes.startswith("已完成")
    with unittest.TestCase().assertRaises(ValidationError):
        CompetenceAssessmentCreate(**{**assessment, "user_id": -1})
    for field in ("test_type", "method_code", "assessment_notes", "evidence_reference"):
        with unittest.TestCase().assertRaises(ValidationError):
            CompetenceAssessmentCreate(**{**assessment, field: "   "})


def test_authorization_period_rejects_zero_or_negative_duration():
    from app.schemas_personnel import AuthorizationCreate

    start = datetime.now(timezone.utc)
    for end in (start, start - timedelta(seconds=1)):
        with unittest.TestCase().assertRaises(ValidationError):
            AuthorizationCreate(
                user_id=12, test_type="final", method_code="OPTO-FINAL-01",
                scope_description="光耦最终测试受控项目", valid_from=start, valid_until=end,
            )


def test_competence_review_due_query_returns_latest_assessment_only_for_active_users():
    from sqlalchemy.dialects import postgresql
    from app.api.personnel import _competence_review_due_query

    statement = _competence_review_due_query(at=datetime.now(timezone.utc))
    compiled = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
    assert "join users" in compiled
    assert "users.is_active is true" in compiled
    assert "personnel_competence_assessments.review_due_at <=" in compiled
    assert "not (exists" in compiled
    assert "personnel_competence_assessments.method_code" in compiled
    assert "order by personnel_competence_assessments.review_due_at asc" in compiled


def test_authorization_expiry_query_lists_only_active_personnel_and_orders_by_expiry():
    from sqlalchemy.dialects import postgresql
    from app.api.personnel import _authorization_expiry_query

    statement = _authorization_expiry_query(now=datetime.now(timezone.utc), cutoff=datetime.now(timezone.utc) + timedelta(days=30))
    compiled = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
    assert "join users" in compiled
    assert "users.is_active is true" in compiled
    assert "personnel_authorizations.status = 'active'" in compiled
    assert "personnel_authorizations.valid_until is not null" in compiled
    assert "personnel_authorizations.valid_until <=" in compiled
    assert "personnel_authorizations.valid_from <=" in compiled
    assert "order by personnel_authorizations.valid_until asc" in compiled
    assert " limit " not in compiled


def test_authorization_period_compares_naive_and_aware_datetimes_as_utc():
    from app.schemas_personnel import AuthorizationCreate

    naive_start = datetime(2026, 12, 1, 9, 0, 0)
    aware_before_end = datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)
    with unittest.TestCase().assertRaises(ValidationError):
        AuthorizationCreate(
            user_id=12, test_type="final", method_code="OPTO-FINAL-01",
            scope_description="光耦最终测试受控项目",
            valid_from=naive_start, valid_until=aware_before_end,
        )

    aware_start = datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone.utc)
    naive_before_end = datetime(2026, 12, 1, 8, 0, 0)
    with unittest.TestCase().assertRaises(ValidationError):
        AuthorizationCreate(
            user_id=12, test_type="final", method_code="OPTO-FINAL-01",
            scope_description="光耦最终测试受控项目",
            valid_from=aware_start, valid_until=naive_before_end,
        )


def test_authorization_period_accepts_mixed_timezones_when_ordered_in_utc():
    from app.schemas_personnel import AuthorizationCreate

    item = AuthorizationCreate(
        user_id=12, test_type="final", method_code="OPTO-FINAL-01",
        scope_description="光耦最终测试受控项目",
        valid_from=datetime(2026, 12, 1, 9, 0, 0),
        valid_until=datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc),
    )
    assert item.valid_until is not None



def test_personnel_authorization_allows_only_active_to_revoked_transition():
    from app.models.personnel import PersonnelAuthorization, _guard_authorization_update
    from sqlalchemy.orm.attributes import set_committed_value

    item = PersonnelAuthorization(
        id=1, user_id=12, test_type="final", method_code="OPTO-FINAL-01",
        scope_description="光耦最终测试", status="active",
        valid_from=datetime.now(timezone.utc), authorized_by=9,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    set_committed_value(item, "status", "active")
    item.status = "revoked"
    _guard_authorization_update(None, None, item)


def test_personnel_authorization_rejects_scope_edits_even_when_revoked():
    from app.models.personnel import PersonnelAuthorization, _guard_authorization_update
    from sqlalchemy.orm.attributes import set_committed_value

    item = PersonnelAuthorization(
        id=1, user_id=12, test_type="final", method_code="OPTO-FINAL-01",
        scope_description="光耦最终测试", status="active",
        valid_from=datetime.now(timezone.utc), authorized_by=9,
    )
    set_committed_value(item, "status", "active")
    set_committed_value(item, "scope_description", "光耦最终测试")
    item.status = "revoked"
    item.scope_description = "扩大到可靠性测试"
    with unittest.TestCase().assertRaisesRegex(ValueError, "scope are immutable"):
        _guard_authorization_update(None, None, item)


def test_personnel_authorization_rejects_reactivation_and_deletion():
    from app.models.personnel import (
        PersonnelAuthorization, _guard_authorization_update, _block_authorization_delete,
    )
    from sqlalchemy.orm.attributes import set_committed_value

    item = PersonnelAuthorization(
        id=1, user_id=12, test_type="final", method_code="OPTO-FINAL-01",
        scope_description="光耦最终测试", status="revoked",
        valid_from=datetime.now(timezone.utc), authorized_by=9,
    )
    set_committed_value(item, "status", "revoked")
    item.status = "active"
    with unittest.TestCase().assertRaisesRegex(ValueError, "active-to-revoked"):
        _guard_authorization_update(None, None, item)
    with unittest.TestCase().assertRaisesRegex(ValueError, "cannot be deleted"):
        _block_authorization_delete(None, None, item)


def test_authorization_expiry_and_competence_review_boundaries_are_strict():
    from types import SimpleNamespace
    from app.api.personnel import _authorization_and_assessment_are_current

    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    authorization = SimpleNamespace(
        status="active",
        valid_from=datetime(2026, 12, 4, 11, 0),
        valid_until=datetime(2026, 12, 4, 12, 1),
    )
    assessment = SimpleNamespace(
        outcome="competent",
        assessed_at=datetime(2026, 12, 4, 11, 0),
        review_due_at=datetime(2026, 12, 4, 12, 1),
    )
    assert _authorization_and_assessment_are_current(
        authorization=authorization, assessment=assessment, at=now,
    )
    authorization.valid_until = now
    assert not _authorization_and_assessment_are_current(
        authorization=authorization, assessment=assessment, at=now,
    )
    authorization.valid_until = now + timedelta(seconds=1)
    assessment.review_due_at = now
    assert not _authorization_and_assessment_are_current(
        authorization=authorization, assessment=assessment, at=now,
    )


def test_authorization_requires_competence_assessed_before_authorization_start():
    from types import SimpleNamespace
    from app.api.personnel import _authorization_and_assessment_are_current

    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    authorization = SimpleNamespace(
        status="active", valid_from=datetime(2026, 12, 4, 11, 0, tzinfo=timezone.utc),
        valid_until=None,
    )
    assessment = SimpleNamespace(
        outcome="competent",
        assessed_at=datetime(2026, 12, 4, 11, 1, tzinfo=timezone.utc),
        review_due_at=None,
    )
    assert not _authorization_and_assessment_are_current(
        authorization=authorization, assessment=assessment, at=now,
    )


class AuthorizationExpiryEndpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_expiring_endpoint_supplies_current_time_and_cutoff(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        import app.api.personnel as personnel_api

        rows = SimpleNamespace(all=lambda: [])
        db = SimpleNamespace(scalars=AsyncMock(return_value=rows))
        captured = {}
        def capture_query(*, now, cutoff):
            captured["now"] = now
            captured["cutoff"] = cutoff
            return object()
        with patch.object(personnel_api, "_authorization_expiry_query", side_effect=capture_query):
            await personnel_api.list_authorizations_expiring(None, db, within_days=7)
        self.assertLessEqual(captured["now"], captured["cutoff"])
        self.assertEqual(captured["cutoff"] - captured["now"], timedelta(days=7))


def test_personnel_competence_audit_snapshot_preserves_full_assessment_provenance():
    from types import SimpleNamespace
    from app.api.personnel import _personnel_competence_audit_snapshot

    assessed = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
    review_due = datetime(2027, 6, 1, 9, tzinfo=timezone.utc)
    item = SimpleNamespace(
        id=31, user_id=12, test_type="reliability", method_code="OPTO-HTRB-01",
        assessment_type="witness", outcome="competent",
        assessment_notes="Observed setup, execution, data review and acceptance decision",
        evidence_reference="WITNESS-031.pdf", assessed_at=assessed,
        review_due_at=review_due, assessor_id=9, created_at=assessed,
    )
    snapshot = _personnel_competence_audit_snapshot(item)
    assert snapshot == {
        "assessment_id": 31, "user_id": 12, "test_type": "reliability",
        "method_code": "OPTO-HTRB-01", "assessment_type": "witness",
        "outcome": "competent",
        "assessment_notes": "Observed setup, execution, data review and acceptance decision",
        "evidence_reference": "WITNESS-031.pdf",
        "assessed_at": assessed.isoformat(), "review_due_at": review_due.isoformat(),
        "assessor_id": 9, "created_at": assessed.isoformat(),
    }


def test_personnel_authorization_audit_snapshot_preserves_scope_and_validity():
    from types import SimpleNamespace
    from app.api.personnel import _personnel_authorization_audit_snapshot

    start = datetime(2026, 12, 1, 9, tzinfo=timezone.utc)
    end = datetime(2027, 12, 1, 9, tzinfo=timezone.utc)
    item = SimpleNamespace(
        id=41, user_id=12, test_type="final", method_code="OPTO-FINAL-01",
        scope_description="Optocoupler final electrical test", status="revoked",
        valid_from=start, valid_until=end, authorized_by=8,
        evidence_reference="AUTH-041.pdf", created_at=start,
    )
    snapshot = _personnel_authorization_audit_snapshot(item)
    assert snapshot["authorization_id"] == 41
    assert snapshot["scope_description"] == "Optocoupler final electrical test"
    assert snapshot["status"] == "revoked"
    assert snapshot["valid_from"] == start.isoformat()
    assert snapshot["valid_until"] == end.isoformat()
    assert snapshot["authorized_by"] == 8
    assert snapshot["evidence_reference"] == "AUTH-041.pdf"



def test_authorization_persisted_period_is_normalized_to_utc():
    from app.api.personnel import _normalized_authorization_period

    start, end = _normalized_authorization_period(
        datetime(2026, 12, 1, 9, 0, 0),
        datetime(2026, 12, 1, 19, 0, 0, tzinfo=timezone(timedelta(hours=9))),
    )
    assert start == datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone.utc)
    assert end == datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)
    assert start.tzinfo == timezone.utc
    assert end.tzinfo == timezone.utc



def test_competence_assessment_orm_insert_requires_independent_active_assessor_and_evidence():
    from types import SimpleNamespace
    from app.models.personnel import _validate_competence_assessment_insert

    class Result:
        def mappings(self): return self
        def first(self): return {"is_active": True}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        user_id=12, assessor_id=9, test_type="final", method_code="OPTO-FINAL-01",
        assessment_type="practical", outcome="competent",
        assessment_notes="Assessor observed the full controlled final test procedure and verified decisions.",
        evidence_reference="COMP-2026-001.pdf",
        assessed_at=datetime.now(timezone.utc) - timedelta(days=1),
        review_due_at=datetime.now(timezone.utc) + timedelta(days=365),
        created_at=datetime.now(timezone.utc),
    )
    _validate_competence_assessment_insert(None, Connection(), SimpleNamespace(**base))
    for field, value in (
        ("user_id", True), ("assessor_id", 12), ("assessment_type", "unknown"),
        ("outcome", "approved"), ("assessment_notes", "short"),
        ("evidence_reference", "x"), ("assessed_at", datetime(2026, 12, 1)),
        ("review_due_at", base["assessed_at"] - timedelta(days=1)),
    ):
        with pytest.raises(ValueError):
            _validate_competence_assessment_insert(
                None, Connection(), SimpleNamespace(**{**base, field: value})
            )


def test_personnel_authorization_orm_insert_requires_current_competence_and_no_overlap():
    from types import SimpleNamespace
    from app.models.personnel import _validate_personnel_authorization_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))
    now = datetime.now(timezone.utc)
    base = dict(
        user_id=12, test_type="final", method_code="OPTO-FINAL-01",
        scope_description="Optocoupler final electrical test",
        status=None, valid_from=now + timedelta(days=1),
        valid_until=now + timedelta(days=365), authorized_by=9,
        evidence_reference="AUTH-2026-001.pdf", created_at=now,
    )
    rows = [
        {"is_active": True},
        {"is_active": True},
        {"outcome": "competent", "assessed_at": now - timedelta(days=2), "review_due_at": now + timedelta(days=400)},
        None,
    ]
    item = SimpleNamespace(**base)
    _validate_personnel_authorization_insert(None, Connection(rows), item)
    assert item.status == "active"

    for field, value in (
        ("user_id", True), ("authorized_by", 12), ("status", "revoked"),
        ("valid_from", datetime(2026, 12, 1)),
    ):
        with pytest.raises(ValueError):
            _validate_personnel_authorization_insert(
                None,
                Connection([
                    {"is_active": True}, {"is_active": True},
                    {"outcome": "competent", "assessed_at": now - timedelta(days=2), "review_due_at": now + timedelta(days=400)},
                    None,
                ]),
                SimpleNamespace(**{**base, field: value}),
            )


def test_personnel_authorization_orm_insert_rejects_missing_competence_and_overlapping_period():
    from types import SimpleNamespace
    from app.models.personnel import _validate_personnel_authorization_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))
    now = datetime.now(timezone.utc)
    base = dict(
        user_id=12, test_type="final", method_code="OPTO-FINAL-01",
        scope_description="Optocoupler final electrical test",
        status="active", valid_from=now + timedelta(days=1),
        valid_until=None, authorized_by=9, evidence_reference=None, created_at=now,
    )
    with pytest.raises(ValueError, match="competent assessment"):
        _validate_personnel_authorization_insert(
            None, Connection([{"is_active": True}, {"is_active": True}, None]), SimpleNamespace(**base)
        )
    with pytest.raises(ValueError, match="overlaps"):
        _validate_personnel_authorization_insert(
            None,
            Connection([
                {"is_active": True}, {"is_active": True},
                {"outcome": "competent", "assessed_at": now - timedelta(days=2), "review_due_at": None},
                {"id": 88},
            ]),
            SimpleNamespace(**base),
        )



def test_competence_assessment_schema_requires_timezone_aware_assessment_dates():
    values = {
        "user_id": 12, "test_type": "final", "method_code": "OPTO-FINAL-01",
        "assessment_type": "practical", "outcome": "competent",
        "assessment_notes": "Assessor observed the full controlled test procedure and verified decisions.",
        "evidence_reference": "COMP-2026-101.pdf",
        "assessed_at": datetime.now(timezone.utc) - timedelta(days=1),
    }
    with unittest.TestCase().assertRaises(ValidationError):
        CompetenceAssessmentCreate(**{**values, "assessed_at": datetime(2026, 12, 1)})
    with unittest.TestCase().assertRaises(ValidationError):
        CompetenceAssessmentCreate(**{
            **values, "review_due_at": datetime(2027, 1, 1),
        })


def test_competence_assessment_requires_active_assessor_and_nonfuture_creation_timestamp():
    from types import SimpleNamespace
    from app.models.personnel import _validate_competence_assessment_insert

    now = datetime.now(timezone.utc)
    base = dict(
        user_id=12, assessor_id=9, test_type="reliability", method_code="OPTO-HTRB-01",
        assessment_type="witness", outcome="competent",
        assessment_notes="Observed setup, execution, data review and acceptance decision.",
        evidence_reference="WITNESS-2026-001.pdf",
        assessed_at=now - timedelta(days=1), review_due_at=now + timedelta(days=90),
        created_at=now,
    )

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row

    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    with pytest.raises(ValueError, match="active independent assessor"):
        _validate_competence_assessment_insert(
            None, Connection([{"is_active": True}, {"is_active": False}]),
            SimpleNamespace(**base),
        )

    with pytest.raises(ValueError, match="created_at cannot be in the future"):
        _validate_competence_assessment_insert(
            None, Connection([{"is_active": True}, {"is_active": True}]),
            SimpleNamespace(**{**base, "created_at": now + timedelta(minutes=1)}),
        )


def test_personnel_authorization_orm_insert_requires_active_issuer():
    from types import SimpleNamespace
    from app.models.personnel import _validate_personnel_authorization_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    now = datetime.now(timezone.utc)
    item = SimpleNamespace(
        user_id=12, authorized_by=9, test_type="final", method_code="OPTO-FINAL-01",
        scope_description="Optocoupler final electrical test", status="active",
        valid_from=now + timedelta(days=1), valid_until=None,
        evidence_reference=None, created_at=now,
    )
    with pytest.raises(ValueError, match="active independent issuer"):
        _validate_personnel_authorization_insert(
            None, Connection([{"is_active": True}, {"is_active": False}]),
            item,
        )


def test_qualification_change_impact_flags_measurements_after_revocation_and_noncompetent_assessment():
    from types import SimpleNamespace
    from app.api.personnel import _qualification_change_impact

    captured = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
    revoked = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    authorization = SimpleNamespace(
        id=41, user_id=12, test_type="final", method_code="OPTO-FINAL-01",
        status="revoked",
    )
    measurement = SimpleNamespace(
        id=101, entity_type="laboratory_optocoupler_test_record", entity_id="501",
        action="laboratory.optocoupler_test.record", created_at=captured,
        details={
            "sample_code": "S-2026-001", "parameter_code": "VCE_SAT",
            "measured_at": captured.isoformat(),
            "personnel_qualification_snapshot": {
                "user_id": 12, "captured_at": captured.isoformat(),
                "scopes": [{
                    "test_type": "final",
                    "authorization": {"id": 41, "valid_until": None},
                    "competence_assessment": {"id": 7, "review_due_at": None},
                }],
            },
        },
    )
    revocation = SimpleNamespace(
        id=102, entity_type="personnel_authorization", entity_id="41",
        action="personnel.authorization.revoke", created_at=revoked, details={},
    )
    failed_assessment = SimpleNamespace(
        id=103, action="personnel.competence_assessment.create", created_at=revoked,
        details={"assessment_id": 8, "user_id": 12, "test_type": "final",
                 "method_code": "OPTO-FINAL-01", "outcome": "not_competent",
                 "assessed_at": revoked.isoformat()},
    )
    result = _qualification_change_impact(
        authorization=authorization, record_audits=[measurement],
        revocation_audits=[revocation], competence_audits=[failed_assessment],
    )
    assert result["impact_count"] == 1
    assert result["requires_human_impact_disposition"] is True
    assert result["read_only"] is True
    assert {reason["code"] for reason in result["impacted_measurements"][0]["reasons"]} == {
        "measurement_after_authorization_revocation",
        "measurement_after_noncompetent_assessment",
    }


def test_qualification_change_impact_does_not_flag_measurements_before_change():
    from types import SimpleNamespace
    from app.api.personnel import _qualification_change_impact

    captured = datetime(2026, 12, 8, 10, tzinfo=timezone.utc)
    changed = datetime(2026, 12, 9, 10, tzinfo=timezone.utc)
    authorization = SimpleNamespace(
        id=42, user_id=13, test_type="reliability", method_code="OPTO-HTRB-01",
        status="revoked",
    )
    measurement = SimpleNamespace(
        id=201, entity_type="laboratory_optocoupler_test_record", entity_id="601",
        action="laboratory.optocoupler_test.record", created_at=captured,
        details={"sample_code": "S-2026-002", "parameter_code": "HTRB",
                 "measured_at": captured.isoformat(),
                 "personnel_qualification_snapshot": {
                     "user_id": 13, "captured_at": captured.isoformat(),
                     "scopes": [{"test_type": "reliability",
                                 "authorization": {"id": 42, "valid_until": None},
                                 "competence_assessment": {"id": 9, "review_due_at": None}}],
                 }},
    )
    revocation = SimpleNamespace(
        id=202, entity_type="personnel_authorization", entity_id="42",
        action="personnel.authorization.revoke", created_at=changed, details={},
    )
    result = _qualification_change_impact(
        authorization=authorization, record_audits=[measurement],
        revocation_audits=[revocation], competence_audits=[],
    )
    assert result["impact_count"] == 0
    assert result["integrity_status"] == "consistent"



def test_personnel_due_worklist_queries_support_stable_pagination_and_complete_count():
    from sqlalchemy import func, select
    from sqlalchemy.dialects import postgresql
    from app.api.personnel import _authorization_expiry_query, _competence_review_due_query

    now = datetime(2026, 12, 16, tzinfo=timezone.utc)
    authorization_query = _authorization_expiry_query(now=now, cutoff=now + timedelta(days=30))
    competence_query = _competence_review_due_query(at=now + timedelta(days=30))
    for query in (authorization_query, competence_query):
        page_sql = str(query.limit(100).offset(200).compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
        count_sql = str(
            select(func.count()).select_from(query.order_by(None).limit(None).subquery())
            .compile(dialect=postgresql.dialect())
        ).lower()
        assert "limit 100 offset 200" in page_sql
        assert "count(*)" in count_sql
        assert "limit" not in count_sql


def test_personnel_paged_worklist_queries_have_no_hidden_row_caps():
    from app.api.personnel import _authorization_expiry_query, _competence_review_due_query, router
    from sqlalchemy.dialects import postgresql

    now = datetime.now(timezone.utc)
    for statement in (
        _authorization_expiry_query(now=now, cutoff=now + timedelta(days=30)),
        _competence_review_due_query(at=now + timedelta(days=30)),
    ):
        compiled = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
        assert " limit " not in compiled
    paths = {route.path for route in router.routes}
    assert "/api/personnel-authorizations/expiring/paged" in paths
    assert "/api/personnel-authorizations/competence-assessments/review-due/paged" in paths
