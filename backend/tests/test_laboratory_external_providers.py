import unittest
import pytest
from datetime import datetime, timezone, date
from fastapi import HTTPException

from app.api.laboratory_external_providers import (
    _validate_provider_approval,
    _validate_provider_evaluation,
    ExternalProviderCreate,
    ExternalProviderEvaluationCreate,
    _provider_evaluation_alert,
    _build_external_provider_evaluation_alerts,
    calculate_provider_quality_score,
    _classify_provider_recurrence,
    _provider_recurrence_window,
    _provider_recurrence_response,
)
from app.models.laboratory_external_providers import LaboratoryExternalProviderEvaluation, _block_provider_evaluation_mutation, _block_provider_evaluation_delete


class ExternalProviderControlTests(unittest.TestCase):
    def test_provider_create_trims_and_validates_risk(self):
        payload = ExternalProviderCreate(
            provider_code=" CAL-001 ", provider_name=" Calibration Lab ",
            service_category=" calibration ", supplied_scope="Temperature calibration",
            risk_level="high", evaluation_criteria="Accreditation and traceability",
        )
        self.assertEqual(payload.provider_code, "CAL-001")
        self.assertEqual(payload.risk_level, "high")
        with self.assertRaises(Exception):
            ExternalProviderCreate(
                provider_code="X", provider_name="Y", service_category="Z",
                supplied_scope="Scope", risk_level="critical", evaluation_criteria="Criteria",
            )

    def test_provider_approval_requires_independent_acceptable_evaluation(self):
        _validate_provider_approval(status="pending", created_by=4, actor_id=5, latest_result="acceptable", next_review_date=date(2027, 1, 1))
        with self.assertRaises(HTTPException) as same_actor:
            _validate_provider_approval(status="pending", created_by=4, actor_id=4, latest_result="acceptable", next_review_date=date(2027, 1, 1))
        self.assertEqual(same_actor.exception.status_code, 403)
        _validate_provider_approval(
            status="suspended", created_by=4, actor_id=5, latest_result="acceptable",
            latest_evaluation_date=datetime(2026, 12, 4, tzinfo=timezone.utc),
            next_review_date=date(2027, 1, 1),
            suspended_at=datetime(2026, 12, 3, tzinfo=timezone.utc),
        )
        with self.assertRaises(HTTPException):
            _validate_provider_approval(
                status="suspended", created_by=4, actor_id=5, latest_result="acceptable",
                latest_evaluation_date=datetime(2026, 12, 2, tzinfo=timezone.utc),
                next_review_date=date(2027, 1, 1),
                suspended_at=datetime(2026, 12, 3, tzinfo=timezone.utc),
            )
        for status, result in (("approved", "acceptable"), ("pending", "conditional"), ("pending", None)):
            with self.subTest(status=status, result=result), self.assertRaises(HTTPException):
                _validate_provider_approval(status=status, created_by=4, actor_id=5, latest_result=result, next_review_date=date(2027, 1, 1))
        with self.assertRaises(HTTPException):
            _validate_provider_approval(status="pending", created_by=4, actor_id=5, latest_result="acceptable", next_review_date=None)
        with self.assertRaises(HTTPException) as overdue_review:
            _validate_provider_approval(status="pending", created_by=4, actor_id=5, latest_result="acceptable", next_review_date=date(2026, 12, 3), today=date(2026, 12, 4))
        self.assertEqual(overdue_review.exception.status_code, 409)

    def test_evaluation_payload_requires_next_review_date(self):
        with self.assertRaises(Exception):
            ExternalProviderEvaluationCreate(
                result="acceptable",
                evaluation_date=datetime(2026, 12, 4, tzinfo=timezone.utc),
                criteria_summary="Scope and traceability reviewed",
            )
        with self.assertRaises(Exception):
            ExternalProviderEvaluationCreate(
                result="acceptable",
                evaluation_date=datetime(2026, 12, 4),
                next_review_date=date(2027, 1, 1),
                criteria_summary="Scope and traceability reviewed",
            )
        payload = ExternalProviderEvaluationCreate(
            result="acceptable",
            evaluation_date=datetime(2026, 12, 4, tzinfo=timezone.utc),
            next_review_date=date(2027, 1, 1),
            criteria_summary="Scope and traceability reviewed",
        )
        self.assertEqual(payload.next_review_date, date(2027, 1, 1))

    def test_provider_evaluation_date_and_status_rules(self):
        fixed_now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        _validate_provider_evaluation(
            status="pending", result="acceptable",
            next_review_date=date(2027, 1, 1),
            evaluation_date=datetime(2026, 12, 3, tzinfo=timezone.utc),
            now=fixed_now,
        )
        with self.assertRaises(HTTPException) as future:
            _validate_provider_evaluation(
                status="pending", result="acceptable",
                next_review_date=date(2027, 1, 1),
                evaluation_date=datetime(2026, 12, 5, tzinfo=timezone.utc),
                now=fixed_now,
            )
        self.assertEqual(future.exception.status_code, 422)
        with self.assertRaises(HTTPException) as naive:
            _validate_provider_evaluation(
                status="pending", result="acceptable",
                next_review_date=date(2027, 1, 1),
                evaluation_date=datetime(2026, 12, 3),
                now=fixed_now,
            )
        self.assertEqual(naive.exception.status_code, 422)
        with self.assertRaises(HTTPException):
            _validate_provider_evaluation(
                status="pending", result="acceptable",
                next_review_date=date(2026, 1, 1),
                evaluation_date=datetime(2026, 12, 3, tzinfo=timezone.utc),
            )
        _validate_provider_evaluation(
            status="suspended", result="acceptable",
            next_review_date=date.today(),
            evaluation_date=datetime.now(timezone.utc),
        )
        with self.assertRaises(HTTPException):
            _validate_provider_evaluation(
                status="suspended", result="acceptable",
                next_review_date=None,
                evaluation_date=datetime.now(timezone.utc),
            )

    def test_provider_evaluation_alert_classification(self):
        today = date(2026, 12, 4)
        self.assertEqual(_provider_evaluation_alert(status="approved", next_review_date=date(2026, 12, 3), today=today, days_ahead=30), "overdue")
        self.assertEqual(_provider_evaluation_alert(status="approved", next_review_date=date(2026, 12, 20), today=today, days_ahead=30), "due_soon")
        self.assertIsNone(_provider_evaluation_alert(status="approved", next_review_date=date(2027, 2, 1), today=today, days_ahead=30))
        self.assertEqual(_provider_evaluation_alert(status="approved", next_review_date=None, today=today, days_ahead=30), "no_review_date")
        self.assertIsNone(_provider_evaluation_alert(status="pending", next_review_date=None, today=today, days_ahead=30))

    def test_provider_quality_score_is_transparent_capped_and_advisory(self):
        result = calculate_provider_quality_score(rejected_reports=1, overdue_deliveries=2,
            linked_nonconformities=1, overdue_capa_actions=1, failed_capa_verifications=1)
        self.assertEqual(result["score"], 56)
        self.assertEqual(result["risk_grade"], "high")
        self.assertTrue(result["is_advisory"])
        capped = calculate_provider_quality_score(rejected_reports=99, overdue_deliveries=99,
            linked_nonconformities=99, overdue_capa_actions=99, failed_capa_verifications=99)
        self.assertEqual(capped["score"], 0)
        self.assertEqual(capped["risk_grade"], "high")

    def test_supplier_recurrence_classification(self):
        self.assertEqual(_classify_provider_recurrence(1), "isolated")
        self.assertEqual(_classify_provider_recurrence(2), "recurring")
        self.assertEqual(_classify_provider_recurrence(4), "repeated")

    def test_supplier_recurrence_response_always_includes_window_bounds(self):
        start = datetime(2026, 11, 5, 7, 30, tzinfo=timezone.utc)
        end = datetime(2026, 12, 5, 7, 30, tzinfo=timezone.utc)
        expected = {
            "window_days": 30,
            "window_start": "2026-11-05T07:30:00+00:00",
            "window_end": "2026-12-05T07:30:00+00:00",
        }
        populated = _provider_recurrence_response(
            days=30, window_start=start, window_end=end,
            items=[{"provider_id": 7, "occurrences": 2}],
        )
        empty = _provider_recurrence_response(
            days=30, window_start=start, window_end=end, items=[],
        )
        self.assertEqual({key: populated[key] for key in expected}, expected)
        self.assertEqual({key: empty[key] for key in expected}, expected)
        self.assertEqual(populated["items"], [{"provider_id": 7, "occurrences": 2}])
        self.assertEqual(empty["items"], [])

    def test_supplier_recurrence_window_is_utc_and_excludes_future_records(self):
        now = datetime(2026, 12, 5, 7, 30, tzinfo=timezone.utc)
        start, end = _provider_recurrence_window(days=30, now=now)
        self.assertEqual(end, now)
        self.assertEqual((end - start).days, 30)
        self.assertEqual(start.isoformat(), "2026-11-05T07:30:00+00:00")
        self.assertEqual(end.isoformat(), "2026-12-05T07:30:00+00:00")
        with self.assertRaises(ValueError):
            _provider_recurrence_window(days=30, now=datetime(2026, 12, 5, 7, 30))
        with self.assertRaises(HTTPException):
            _provider_recurrence_window(days=29, now=now)

    def test_provider_evaluation_is_append_only(self):
        item = LaboratoryExternalProviderEvaluation(
            id=1, provider_id=2, result="acceptable",
            evaluation_date=datetime.now(timezone.utc),
            criteria_summary="Traceability checked", evaluated_by=7,
        )
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_provider_evaluation_mutation(None, None, item)
        with self.assertRaisesRegex(ValueError, "append-only"):
            _block_provider_evaluation_delete(None, None, item)

    def test_provider_evaluation_foreign_keys_restrict_parent_deletion(self):
        expected = {"provider_id": "RESTRICT", "evaluated_by": "RESTRICT"}
        for column_name, ondelete in expected.items():
            foreign_key = next(
                fk for fk in LaboratoryExternalProviderEvaluation.__table__.foreign_keys
                if fk.parent.name == column_name
            )
            self.assertEqual(foreign_key.ondelete, ondelete)


if __name__ == "__main__":
    unittest.main()


def test_external_provider_code_has_database_unique_constraint():
    from app.models.laboratory_external_providers import LaboratoryExternalProvider

    column = LaboratoryExternalProvider.__table__.c.provider_code
    assert column.unique is True
    assert column.index is True


def test_external_provider_evaluation_optional_evidence_normalizes_blank_to_none():
    payload = ExternalProviderEvaluationCreate(
        result="acceptable",
        evaluation_date=datetime(2026, 12, 4, tzinfo=timezone.utc),
        next_review_date=date(2027, 1, 1),
        criteria_summary="Traceability and scope reviewed",
        evidence_reference="   ",
    )
    assert payload.evidence_reference is None



class ExternalProviderOrmLifecycleGuardTests(unittest.TestCase):
    def _provider(self, status="pending"):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.laboratory_external_providers import LaboratoryExternalProvider
        provider = LaboratoryExternalProvider(
            id=1, provider_code="CAL-001", provider_name="Calibration Lab",
            service_category="calibration", supplied_scope="Temperature calibration",
            risk_level="high", evaluation_criteria="Accreditation and traceability",
            status=status, created_by=10, approved_by=None, approved_at=None,
            suspended_by=None, suspended_at=None, suspension_reason=None,
        )
        for attribute in provider.__mapper__.column_attrs:
            set_committed_value(provider, attribute.key, getattr(provider, attribute.key))
        return provider

    def test_provider_identity_and_qualification_scope_are_immutable(self):
        from app.models.laboratory_external_providers import _guard_external_provider_update
        for field, value in (
            ("provider_code", "CAL-002"), ("provider_name", "Other Lab"),
            ("service_category", "testing"), ("supplied_scope", "Different scope"),
            ("risk_level", "low"), ("evaluation_criteria", "Other criteria"),
            ("created_by", 11),
        ):
            provider = self._provider()
            setattr(provider, field, value)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "immutable"):
                _guard_external_provider_update(None, None, provider)

    def test_approval_requires_actor_and_timestamp_and_clears_suspension(self):
        from app.models.laboratory_external_providers import _guard_external_provider_update
        provider = self._provider("pending")
        provider.status = "approved"
        provider.approved_by = 20
        provider.approved_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        _guard_external_provider_update(None, None, provider)

        incomplete = self._provider("pending")
        incomplete.status = "approved"
        with self.assertRaisesRegex(ValueError, "approval requires"):
            _guard_external_provider_update(None, None, incomplete)

        stale_suspension = self._provider("suspended")
        stale_suspension.status = "approved"
        stale_suspension.approved_by = 20
        stale_suspension.approved_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        stale_suspension.suspended_by = 30
        stale_suspension.suspended_at = datetime(2026, 12, 6, tzinfo=timezone.utc)
        stale_suspension.suspension_reason = "old issue"
        with self.assertRaisesRegex(ValueError, "suspension provenance"):
            _guard_external_provider_update(None, None, stale_suspension)

    def test_suspension_requires_reason_actor_and_timestamp(self):
        from app.models.laboratory_external_providers import _guard_external_provider_update
        provider = self._provider("approved")
        provider.status = "suspended"
        provider.suspended_by = 21
        provider.suspended_at = datetime(2026, 12, 7, tzinfo=timezone.utc)
        provider.suspension_reason = "Unacceptable monitoring result"
        _guard_external_provider_update(None, None, provider)

        incomplete = self._provider("approved")
        incomplete.status = "suspended"
        with self.assertRaisesRegex(ValueError, "suspension requires"):
            _guard_external_provider_update(None, None, incomplete)

    def test_provider_status_cannot_be_reopened_or_deleted(self):
        from app.models.laboratory_external_providers import (
            _guard_external_provider_update, _block_external_provider_delete,
        )
        provider = self._provider("approved")
        provider.status = "pending"
        with self.assertRaisesRegex(ValueError, "Invalid external provider status"):
            _guard_external_provider_update(None, None, provider)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_external_provider_delete(None, None, provider)

def test_provider_approval_requires_reviewer_independent_of_evaluation_author():
    from app.api.laboratory_external_providers import _validate_provider_approval

    common = dict(
        status="pending", created_by=10, latest_result="acceptable",
        latest_evaluation_date=datetime(2026, 12, 8, tzinfo=timezone.utc),
        next_review_date=date(2027, 1, 1), evaluator_id=20,
        today=date(2026, 12, 9),
    )
    with pytest.raises(HTTPException) as exc:
        _validate_provider_approval(actor_id=20, **common)
    assert exc.value.status_code == 403
    _validate_provider_approval(actor_id=21, **common)

def test_provider_evaluation_result_is_restricted_to_controlled_outcomes():
    for result in ("acceptable", "conditional", "unacceptable"):
        payload = ExternalProviderEvaluationCreate(
            result=result,
            evaluation_date=datetime(2026, 12, 4, tzinfo=timezone.utc),
            next_review_date=date(2027, 1, 1),
            criteria_summary="Scope and traceability reviewed",
        )
        assert payload.result == result
    for result in ("pass", "fail", "pending", "unknown", ""):
        with pytest.raises(Exception):
            ExternalProviderEvaluationCreate(
                result=result,
                evaluation_date=datetime(2026, 12, 4, tzinfo=timezone.utc),
                next_review_date=date(2027, 1, 1),
                criteria_summary="Scope and traceability reviewed",
            )


def test_external_provider_model_insert_requires_pending_unapproved_record():
    from types import SimpleNamespace
    from app.models.laboratory_external_providers import _validate_external_provider_insert

    valid = SimpleNamespace(
        created_by=10, provider_code="CAL-NEW", provider_name="Calibration Lab",
        service_category="calibration", supplied_scope="Temperature calibration",
        evaluation_criteria="Traceability and competence review", risk_level="high",
        status="pending", approved_by=None, approved_at=None, suspended_by=None,
        suspended_at=None, suspension_reason=None, created_at=datetime.now(timezone.utc),
    )
    _validate_external_provider_insert(None, None, valid)
    for changes in (
        {"created_by": True}, {"provider_code": " "}, {"risk_level": "critical"},
        {"status": "approved"}, {"approved_by": 20},
        {"created_at": datetime(2026, 12, 1)},
    ):
        candidate = SimpleNamespace(**(valid.__dict__ | changes))
        with pytest.raises(ValueError):
            _validate_external_provider_insert(None, None, candidate)


def test_external_provider_evaluation_model_insert_validates_traceable_review():
    from types import SimpleNamespace
    from app.models.laboratory_external_providers import _validate_external_provider_evaluation_insert

    valid = SimpleNamespace(
        provider_id=1, evaluated_by=2, result="acceptable",
        evaluation_date=datetime.now(timezone.utc), created_at=datetime.now(timezone.utc),
        next_review_date=date(2027, 1, 1),
        criteria_summary="Competence and traceability evidence reviewed",
        evidence_reference="EV-CAL-2026-001",
    )
    _validate_external_provider_evaluation_insert(None, None, valid)
    for changes in (
        {"provider_id": True}, {"evaluated_by": 0}, {"result": "pass"},
        {"evaluation_date": datetime(2026, 12, 1)},
        {"next_review_date": None}, {"criteria_summary": "x"},
        {"evidence_reference": " "},
    ):
        candidate = SimpleNamespace(**(valid.__dict__ | changes))
        with pytest.raises(ValueError):
            _validate_external_provider_evaluation_insert(None, None, candidate)


def test_external_provider_orm_approval_requires_independent_actor_and_timezone():
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.laboratory_external_providers import _guard_external_provider_update

    provider = ExternalProviderOrmLifecycleGuardTests()._provider("pending")
    provider.status = "approved"
    provider.approved_by = 10
    provider.approved_at = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="cannot approve"):
        _guard_external_provider_update(None, None, provider)

    provider = ExternalProviderOrmLifecycleGuardTests()._provider("pending")
    provider.status = "approved"
    provider.approved_by = 20
    provider.approved_at = datetime(2026, 12, 1)
    with pytest.raises(ValueError, match="timezone-aware"):
        _guard_external_provider_update(None, None, provider)


def test_external_provider_suspension_cannot_rewrite_approval_provenance():
    from app.models.laboratory_external_providers import _guard_external_provider_update

    provider = ExternalProviderOrmLifecycleGuardTests()._provider("approved")
    provider.status = "suspended"
    provider.suspended_by = 21
    provider.suspended_at = datetime.now(timezone.utc)
    provider.suspension_reason = "Unacceptable monitoring result"
    provider.approved_by = 99
    with pytest.raises(ValueError, match="cannot alter approval"):
        _guard_external_provider_update(None, None, provider)



def test_external_provider_alert_builder_rejects_invalid_filters_before_database_access():
    import asyncio
    with pytest.raises(HTTPException) as invalid_days:
        asyncio.run(_build_external_provider_evaluation_alerts(
            None, days_ahead=366, alert_filter=None
        ))
    assert invalid_days.value.status_code == 422
    with pytest.raises(HTTPException) as invalid_filter:
        asyncio.run(_build_external_provider_evaluation_alerts(
            None, days_ahead=30, alert_filter="unknown"
        ))
    assert invalid_filter.value.status_code == 422
