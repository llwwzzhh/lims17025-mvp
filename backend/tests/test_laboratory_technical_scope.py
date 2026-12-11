import unittest
from sqlalchemy.dialects import postgresql
from fastapi import HTTPException
from app.api.laboratory_scope import TechnicalScopeCreate, _validate_scope_approval, _validate_scope_revision_sequence, _locked_scope_method_version_query, _active_scope_coverage_query


def valid_payload(**overrides):
    values = {
        "scope_code": "OPTO-CTR", "revision": 1, "product_family": "Optocoupler",
        "test_stage": "final", "test_item": "Current transfer ratio", "parameter_code": "CTR",
        "method_document_id": 1, "method_version": "A", "range_min": 0, "range_max": 600,
        "unit": "%", "facility": "Electrical laboratory",
        "measurement_uncertainty": "To be established and approved",
        "decision_rule": "Apply the agreed customer decision rule",
        "change_reason": "Initial capability definition",
    }
    values.update(overrides)
    return values


class TechnicalScopeTests(unittest.TestCase):
    def test_scope_requires_ordered_range_and_explicit_decision_rule(self):
        payload = TechnicalScopeCreate(**valid_payload())
        self.assertEqual(payload.parameter_code, "CTR")
        with self.assertRaises(ValueError):
            TechnicalScopeCreate(**valid_payload(range_min=10, range_max=1))
        with self.assertRaises(ValueError):
            TechnicalScopeCreate(**valid_payload(decision_rule="   "))
        with self.assertRaises(ValueError):
            TechnicalScopeCreate(**valid_payload(range_min=None, range_max=None))
        with self.assertRaises(ValueError):
            TechnicalScopeCreate(**valid_payload(range_min=float("nan")))
        with self.assertRaises(ValueError):
            TechnicalScopeCreate(**valid_payload(test_stage="manufacturing"))
        for field, value in (("revision", True), ("method_document_id", True), ("range_min", True), ("range_max", False)):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValueError):
                    TechnicalScopeCreate(**valid_payload(**{field: value}))

    def test_scope_coverage_requires_exact_active_method_stage_unit_and_range(self):
        from types import SimpleNamespace
        from app.api.laboratory_scope import _technical_scope_covers_observation
        scope = SimpleNamespace(
            status="active", product_family="Optocoupler", test_stage="final",
            parameter_code="CTR", method_document_id=9, method_version="A",
            unit="%", range_min=0.0, range_max=600.0,
        )
        args = dict(scope=scope, product_family="optocoupler", test_stage="final",
                    parameter_code="ctr", method_document_id=9, method_version="A",
                    unit="%", measured_value=600.0)
        self.assertTrue(_technical_scope_covers_observation(**args))
        self.assertFalse(_technical_scope_covers_observation(**{**args, "measured_value": 600.01}))
        self.assertFalse(_technical_scope_covers_observation(**{**args, "measured_value": float("nan")}))
        self.assertFalse(_technical_scope_covers_observation(**{**args, "measured_value": float("inf")}))
        self.assertFalse(_technical_scope_covers_observation(**{**args, "measured_value": float("-inf")}))
        self.assertFalse(_technical_scope_covers_observation(**{**args, "method_version": "B"}))
        self.assertFalse(_technical_scope_covers_observation(**{**args, "test_stage": "reliability"}))
        self.assertFalse(_technical_scope_covers_observation(**{**args, "unit": "mA"}))
        self.assertFalse(_technical_scope_covers_observation(**{**args, "scope": SimpleNamespace(**{**scope.__dict__, "status": "superseded"})}))

    def test_scope_approval_cannot_roll_back_to_an_older_revision(self):
        _validate_scope_revision_sequence(revision=4, previously_approved_revisions=[2, 3])
        with self.assertRaises(HTTPException) as same_revision:
            _validate_scope_revision_sequence(revision=3, previously_approved_revisions=[2, 3])
        self.assertEqual(same_revision.exception.status_code, 409)
        with self.assertRaises(HTTPException) as older_revision:
            _validate_scope_revision_sequence(revision=2, previously_approved_revisions=[3, 5])
        self.assertEqual(older_revision.exception.status_code, 409)
        _validate_scope_revision_sequence(revision=1, previously_approved_revisions=[])

    def test_scope_author_cannot_approve_own_scope(self):
        with self.assertRaises(HTTPException) as caught:
            _validate_scope_approval(status="draft", created_by=7, actor_id=7)
        self.assertEqual(caught.exception.status_code, 403)

    def test_only_draft_scope_can_be_approved(self):
        with self.assertRaises(HTTPException) as caught:
            _validate_scope_approval(status="active", created_by=7, actor_id=8)
        self.assertEqual(caught.exception.status_code, 409)


def test_scope_coverage_query_requires_current_active_approved_method():
    sql = str(_active_scope_coverage_query().compile(
        dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
    )).upper()
    assert "LABORATORY_TECHNICAL_SCOPES.STATUS = 'ACTIVE'" in sql
    assert "CONTROLLED_DOCUMENTS.STATUS = 'ACTIVE'" in sql
    assert "CURRENT_VERSION" in sql
    assert "DOCUMENT_VERSIONS.STATUS = 'APPROVED'" in sql
    assert "DOCUMENT_VERSIONS.VERSION = LABORATORY_TECHNICAL_SCOPES.METHOD_VERSION" in sql
    assert "SELECT DISTINCT" in sql
    assert " LIMIT " not in sql


def test_scope_method_version_query_locks_exact_document_revision():
    sql = str(_locked_scope_method_version_query(9, "A").compile(
        dialect=postgresql.dialect()
    )).upper()
    assert "FOR UPDATE" in sql
    assert "DOCUMENT_VERSIONS" in sql
    assert "DOCUMENT_ID" in sql
    assert "VERSION" in sql


class TechnicalScopeModelProtectionTests(unittest.TestCase):
    def test_scope_model_insert_requires_valid_draft_and_provenance(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from app.models.laboratory_scope import _validate_technical_scope_insert

        valid = SimpleNamespace(
            revision=1, method_document_id=2, created_by=3,
            scope_code="OPTO-CTR", product_family="Optocoupler",
            test_stage="final", test_item="CTR", parameter_code="CTR",
            method_version="A", unit="%", facility="Electrical laboratory",
            decision_rule="Apply approved customer decision rule",
            change_reason="Initial approved capability definition",
            status="draft", approved_by=None, approved_at=None,
            range_min=0.0, range_max=600.0, created_at=datetime.now(timezone.utc),
        )
        _validate_technical_scope_insert(valid)
        for changes in (
            {"status": "active"},
            {"approved_by": 4},
            {"created_by": True},
            {"revision": 0},
            {"method_document_id": False},
            {"range_min": float("inf")},
            {"range_max": True},
            {"test_stage": "manufacturing"},
            {"decision_rule": " "},
            {"created_at": datetime(2026, 12, 1)},
        ):
            candidate = SimpleNamespace(**(valid.__dict__ | changes))
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                _validate_technical_scope_insert(candidate)

    def test_scope_model_only_allows_independent_approval_and_supersession(self):
        from datetime import datetime, timezone
        from app.models.laboratory_scope import (
            LaboratoryTechnicalScope,
            _validate_technical_scope_update,
            _block_technical_scope_delete,
        )
        from sqlalchemy.orm.attributes import set_committed_value

        now = datetime.now(timezone.utc)
        item = LaboratoryTechnicalScope()
        set_committed_value(item, "status", "draft")
        set_committed_value(item, "created_by", 10)
        item.status = "active"
        item.approved_by = 11
        item.approved_at = now
        _validate_technical_scope_update(None, None, item)

        item = LaboratoryTechnicalScope()
        set_committed_value(item, "status", "draft")
        set_committed_value(item, "created_by", 10)
        item.status = "active"
        item.approved_by = 10
        item.approved_at = now
        with self.assertRaisesRegex(ValueError, "cannot approve their own"):
            _validate_technical_scope_update(None, None, item)

        item = LaboratoryTechnicalScope()
        set_committed_value(item, "status", "active")
        set_committed_value(item, "approved_by", 11)
        set_committed_value(item, "approved_at", now)
        item.status = "superseded"
        _validate_technical_scope_update(None, None, item)

        item = LaboratoryTechnicalScope()
        set_committed_value(item, "status", "active")
        set_committed_value(item, "approved_by", 11)
        set_committed_value(item, "approved_at", now)
        item.status = "superseded"
        item.approved_by = 12
        with self.assertRaisesRegex(ValueError, "cannot alter its approved provenance"):
            _validate_technical_scope_update(None, None, item)

        item = LaboratoryTechnicalScope()
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_technical_scope_delete(None, None, item)

    def test_scope_definition_cannot_be_edited_during_approval(self):
        from datetime import datetime, timezone
        from app.models.laboratory_scope import LaboratoryTechnicalScope, _validate_technical_scope_update
        from sqlalchemy.orm.attributes import set_committed_value

        item = LaboratoryTechnicalScope()
        set_committed_value(item, "status", "draft")
        set_committed_value(item, "created_by", 10)
        set_committed_value(item, "decision_rule", "Original rule")
        item.status = "active"
        item.approved_by = 11
        item.approved_at = datetime.now(timezone.utc)
        item.decision_rule = "Changed while approving"
        with self.assertRaisesRegex(ValueError, "definitions are immutable"):
            _validate_technical_scope_update(None, None, item)
