import unittest
import pytest
from fastapi import HTTPException

from app.api.laboratory_governance import (
    ImpartialityRiskCreate,
    ImpartialityRiskReview,
    _validate_impartiality_risk_review,
)


class IndependentLaboratoryImpartialityTests(unittest.TestCase):
    def test_create_payload_trims_text_and_bounds_risk_scores(self):
        payload = ImpartialityRiskCreate(
            risk_code="  IMP-001  ", category="  financial  ",
            activity_scope="  Optocoupler testing  ", risk_source="  Customer pressure  ",
            risk_description="  Customer offers incentive for a favorable result  ",
            inherent_likelihood=4, inherent_impact=5,
            existing_controls="  Independent review  ",
        )
        self.assertEqual(payload.risk_code, "IMP-001")
        self.assertEqual(payload.category, "financial")
        for field in ("inherent_likelihood", "inherent_impact", "owner_user_id"):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    ImpartialityRiskCreate(
                        risk_code="IMP-003", category="other", activity_scope="scope",
                        risk_source="source", risk_description="risk",
                        inherent_likelihood=True if field == "inherent_likelihood" else 2,
                        inherent_impact=True if field == "inherent_impact" else 2,
                        existing_controls="controls",
                        owner_user_id=True if field == "owner_user_id" else None,
                    )
        with self.assertRaises(Exception):
            ImpartialityRiskCreate(
                risk_code="IMP-002", category="other", activity_scope="scope",
                risk_source="source", risk_description="risk",
                inherent_likelihood=6, inherent_impact=2,
                existing_controls="controls",
            )

    def test_reviewer_must_be_independent_from_assessor(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_impartiality_risk_review(
                status="identified", created_by=3, actor_id=3, decision="controlled",
                inherent_likelihood=4, inherent_impact=4,
                residual_likelihood=2, residual_impact=2,
            )
        self.assertEqual(ctx.exception.status_code, 403)

    def test_controlled_risk_requires_residual_score_not_higher(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_impartiality_risk_review(
                status="identified", created_by=3, actor_id=4, decision="controlled",
                inherent_likelihood=2, inherent_impact=2,
                residual_likelihood=3, residual_impact=3,
            )
        self.assertEqual(ctx.exception.status_code, 422)
        _validate_impartiality_risk_review(
            status="identified", created_by=3, actor_id=4, decision="controlled",
            inherent_likelihood=4, inherent_impact=4,
            residual_likelihood=2, residual_impact=3,
        )

    def test_review_rejects_boolean_residual_scores(self):
        for field in ("residual_likelihood", "residual_impact"):
            with self.subTest(field=field):
                with self.assertRaises(ValueError):
                    ImpartialityRiskReview(
                        decision="controlled",
                        residual_likelihood=True if field == "residual_likelihood" else 1,
                        residual_impact=True if field == "residual_impact" else 1,
                        review_notes="Independent review completed",
                    )

    def test_review_decision_validation(self):
        with self.assertRaises(Exception):
            ImpartialityRiskReview(
                decision="close", residual_likelihood=1,
                residual_impact=1, review_notes="not allowed",
            )
        self.assertEqual(
            ImpartialityRiskReview(
                decision="action_required", residual_likelihood=3,
                residual_impact=4, review_notes="  Follow-up required  ",
            ).review_notes,
            "Follow-up required",
        )


if __name__ == "__main__":
    unittest.main()


def test_impartiality_risk_code_has_database_uniqueness_guard():
    from app.models.laboratory_governance import LaboratoryImpartialityRisk

    assert LaboratoryImpartialityRisk.__table__.c.risk_code.unique is True


def test_impartiality_risk_optional_text_normalizes_blank_values():
    from app.api.laboratory_governance import ImpartialityRiskCreate

    payload = ImpartialityRiskCreate(
        risk_code="IMP-OPT-001",
        category="conflict_of_interest",
        activity_scope="Optocoupler reliability testing",
        risk_source="Commercial pressure",
        risk_description="A customer may influence independent test conclusions.",
        affected_party="   ",
        inherent_likelihood=2,
        inherent_impact=4,
        existing_controls="Independent technical review and authorization.",
        proposed_actions="  ",
    )
    assert payload.affected_party is None
    assert payload.proposed_actions is None


class ImpartialityRiskOrmLifecycleGuardTests(unittest.TestCase):
    def _risk(self, status="identified"):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.laboratory_governance import LaboratoryImpartialityRisk

        risk = LaboratoryImpartialityRisk(
            id=1, risk_code="IMP-ORM-001", category="conflict_of_interest",
            activity_scope="Optocoupler final testing", risk_source="Commercial pressure",
            risk_description="Customer attempts to influence the result.",
            affected_party=None, inherent_likelihood=4, inherent_impact=4,
            existing_controls="Independent review", proposed_actions="",
            residual_likelihood=None, residual_impact=None, status=status,
            owner_user_id=12, created_by=10, reviewed_by=None,
            review_decision=None, review_notes=None, reviewed_at=None,
        )
        for attribute in risk.__mapper__.column_attrs:
            set_committed_value(risk, attribute.key, getattr(risk, attribute.key))
        return risk

    def test_original_assessment_cannot_be_rewritten(self):
        from app.models.laboratory_governance import _guard_impartiality_risk_update
        risk = self._risk()
        risk.risk_description = "Changed after review"
        with self.assertRaisesRegex(ValueError, "immutable"):
            _guard_impartiality_risk_update(None, None, risk)

    def test_review_requires_independent_reviewer_and_timezone_aware_provenance(self):
        from datetime import datetime
        from app.models.laboratory_governance import _guard_impartiality_risk_update
        risk = self._risk()
        risk.residual_likelihood = 2
        risk.residual_impact = 2
        risk.status = "controlled"
        risk.review_decision = "controlled"
        risk.reviewed_by = 10
        risk.reviewed_at = datetime(2026, 12, 10, 9, tzinfo=__import__("datetime").timezone.utc)
        risk.review_notes = "Independent review completed"
        with self.assertRaisesRegex(ValueError, "independent reviewer"):
            _guard_impartiality_risk_update(None, None, risk)

        risk = self._risk()
        risk.residual_likelihood = 2
        risk.residual_impact = 2
        risk.status = "controlled"
        risk.review_decision = "controlled"
        risk.reviewed_by = 11
        risk.reviewed_at = datetime(2026, 12, 10, 9)
        risk.review_notes = "Independent review completed"
        with self.assertRaisesRegex(ValueError, "timezone-aware"):
            _guard_impartiality_risk_update(None, None, risk)

    def test_documented_independent_review_is_allowed_but_final_review_cannot_be_overwritten(self):
        from datetime import datetime, timezone
        from app.models.laboratory_governance import _guard_impartiality_risk_update, _block_impartiality_risk_delete
        risk = self._risk()
        risk.residual_likelihood = 2
        risk.residual_impact = 2
        risk.status = "controlled"
        risk.review_decision = "controlled"
        risk.reviewed_by = 11
        risk.reviewed_at = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)
        risk.review_notes = "Independent review completed"
        _guard_impartiality_risk_update(None, None, risk)
        finalized = self._risk(status="controlled")
        finalized.residual_likelihood = 2
        finalized.residual_impact = 2
        finalized.review_decision = "controlled"
        finalized.reviewed_by = 11
        finalized.reviewed_at = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)
        finalized.review_notes = "Prior independent review"
        finalized.reviewed_by = 12
        with self.assertRaisesRegex(ValueError, "cannot be overwritten"):
            _guard_impartiality_risk_update(None, None, finalized)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_impartiality_risk_delete(None, None, risk)

    def test_review_rejects_out_of_range_residual_score(self):
        from datetime import datetime, timezone
        from app.models.laboratory_governance import _guard_impartiality_risk_update
        risk = self._risk()
        risk.residual_likelihood = 6
        risk.residual_impact = 2
        risk.status = "action_required"
        risk.review_decision = "action_required"
        risk.reviewed_by = 11
        risk.reviewed_at = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)
        risk.review_notes = "Further controls are required"
        with self.assertRaisesRegex(ValueError, "between 1 and 5"):
            _guard_impartiality_risk_update(None, None, risk)


    def test_action_required_risk_can_receive_a_new_independent_follow_up_review(self):
        from datetime import datetime, timezone
        from app.models.laboratory_governance import _guard_impartiality_risk_update

        risk = self._risk(status="action_required")
        risk.residual_likelihood = 2
        risk.residual_impact = 3
        risk.review_decision = "action_required"
        risk.reviewed_by = 13
        risk.reviewed_at = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
        risk.review_notes = "Additional controls remain necessary"
        _guard_impartiality_risk_update(None, None, risk)

    def test_review_status_must_match_review_decision(self):
        from datetime import datetime, timezone
        from app.models.laboratory_governance import _guard_impartiality_risk_update

        risk = self._risk()
        risk.residual_likelihood = 2
        risk.residual_impact = 3
        risk.status = "controlled"
        risk.review_decision = "action_required"
        risk.reviewed_by = 13
        risk.reviewed_at = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
        risk.review_notes = "Decision and status mismatch"
        with self.assertRaisesRegex(ValueError, "match the review decision"):
            _guard_impartiality_risk_update(None, None, risk)



def test_impartiality_risk_orm_insert_requires_identified_valid_assessment():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.laboratory_governance import _validate_impartiality_risk_insert

    class Connection: pass
    base = dict(
        created_by=3, owner_user_id=4, risk_code="IMP-ORM-001",
        category="conflict_of_interest", activity_scope="Optocoupler final testing",
        risk_source="Commercial pressure",
        risk_description="Customer attempts to influence an independent test conclusion.",
        affected_party=None, inherent_likelihood=4, inherent_impact=5,
        existing_controls="Independent technical review and authorization.",
        proposed_actions=None, residual_likelihood=None, residual_impact=None,
        status=None, reviewed_by=None, review_decision=None, review_notes=None,
        reviewed_at=None, created_at=datetime.now(timezone.utc),
    )
    payload = SimpleNamespace(**base)
    _validate_impartiality_risk_insert(None, Connection(), payload)
    assert payload.status == "identified"
    for field, value in (
        ("created_by", True), ("owner_user_id", 0), ("inherent_likelihood", True),
        ("inherent_impact", 6), ("status", "controlled"),
        ("reviewed_by", 8), ("created_at", datetime(2026, 12, 1)),
        ("existing_controls", " "),
    ):
        with pytest.raises(ValueError):
            _validate_impartiality_risk_insert(
                None, Connection(), SimpleNamespace(**{**base, field: value})
            )
