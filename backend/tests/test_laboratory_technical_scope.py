import unittest
from sqlalchemy.dialects import postgresql
from fastapi import HTTPException
from app.api.laboratory_scope import TechnicalScopeCreate, _validate_scope_approval, _locked_scope_method_version_query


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

    def test_scope_author_cannot_approve_own_scope(self):
        with self.assertRaises(HTTPException) as caught:
            _validate_scope_approval(status="draft", created_by=7, actor_id=7)
        self.assertEqual(caught.exception.status_code, 403)

    def test_only_draft_scope_can_be_approved(self):
        with self.assertRaises(HTTPException) as caught:
            _validate_scope_approval(status="active", created_by=7, actor_id=8)
        self.assertEqual(caught.exception.status_code, 409)


def test_scope_method_version_query_locks_exact_document_revision():
    sql = str(_locked_scope_method_version_query(9, "A").compile(
        dialect=postgresql.dialect()
    )).upper()
    assert "FOR UPDATE" in sql
    assert "DOCUMENT_VERSIONS" in sql
    assert "DOCUMENT_ID" in sql
    assert "VERSION" in sql
