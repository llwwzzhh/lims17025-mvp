"""Quality gates for optocoupler nonconformity closure."""
import unittest

from fastapi import HTTPException

from datetime import datetime, timezone

from app.api.quality import _validate_nonconformity_risk, _validate_optocoupler_nc_transition


class OptocouplerNonconformityTransitionTests(unittest.TestCase):
    def base(self):
        return {
            "target_status": "closed",
            "immediate_action": "Affected lot held",
            "root_cause": "Fixture contact resistance drift",
            "corrective_action": "Replace fixture and requalify",
            "effectiveness_check": "Follow-up sample set passed",
            "created_by": 10,
            "actor_id": 20,
            "laboratory_optocoupler_test_record_id": 99,
            "effectiveness_verified_by": 30,
            "effectiveness_outcome": "passed",
            "effectiveness_evidence_reference": "evidence://verification/123",
        }

    def test_cannot_advance_without_containment(self):
        values = self.base()
        values["immediate_action"] = None
        with self.assertRaises(HTTPException) as ctx:
            _validate_optocoupler_nc_transition(**values)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_cannot_enter_effectiveness_without_root_cause_and_action(self):
        values = self.base()
        values["target_status"] = "effectiveness_check"
        values["corrective_action"] = None
        with self.assertRaises(HTTPException) as ctx:
            _validate_optocoupler_nc_transition(**values)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_creator_cannot_close_own_nonconformity(self):
        values = self.base()
        values["actor_id"] = values["created_by"]
        with self.assertRaises(HTTPException) as ctx:
            _validate_optocoupler_nc_transition(**values)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_independent_closure_with_complete_evidence_is_allowed(self):
        _validate_optocoupler_nc_transition(**self.base())

    def test_customer_sample_laboratory_failure_requires_containment(self):
        values = self.base()
        values["immediate_action"] = None
        values["laboratory_optocoupler_test_record_id"] = 123
        with self.assertRaises(HTTPException) as ctx:
            _validate_optocoupler_nc_transition(**values)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_customer_sample_laboratory_failure_requires_independent_closure(self):
        values = self.base()
        values["actor_id"] = values["created_by"]
        values["laboratory_optocoupler_test_record_id"] = 123
        with self.assertRaises(HTTPException) as ctx:
            _validate_optocoupler_nc_transition(**values)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_closure_requires_passed_independent_verification_and_evidence(self):
        values = self.base()
        values["effectiveness_outcome"] = "failed"
        with self.assertRaises(HTTPException) as ctx:
            _validate_optocoupler_nc_transition(**values)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_creator_cannot_be_effectiveness_verifier(self):
        values = self.base()
        values["effectiveness_verified_by"] = values["created_by"]
        with self.assertRaises(HTTPException) as ctx:
            _validate_optocoupler_nc_transition(**values)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_missing_verification_evidence_blocks_closure(self):
        values = self.base()
        values["effectiveness_evidence_reference"] = None
        with self.assertRaises(HTTPException) as ctx:
            _validate_optocoupler_nc_transition(**values)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_non_optocoupler_record_does_not_receive_specialized_gate(self):
        values = self.base()
        values["laboratory_optocoupler_test_record_id"] = None
        values["immediate_action"] = None
        _validate_optocoupler_nc_transition(**values)


class NonconformityRiskClassificationTests(unittest.TestCase):
    def test_high_risk_requires_due_date(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_nonconformity_risk(
                risk_level="high", risk_assessment="Potential customer impact", due_at=None,
            )
        self.assertEqual(ctx.exception.status_code, 422)

    def test_critical_risk_requires_substantive_assessment(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_nonconformity_risk(
                risk_level="critical", risk_assessment="  too short ", due_at=datetime.now(timezone.utc),
            )
        self.assertEqual(ctx.exception.status_code, 422)

    def test_high_risk_with_due_date_and_assessment_is_allowed(self):
        _validate_nonconformity_risk(
            risk_level="high", risk_assessment="Potential customer impact assessed",
            due_at=datetime.now(timezone.utc),
        )

    def test_low_risk_does_not_require_assessment_or_due_date(self):
        _validate_nonconformity_risk(risk_level="low", risk_assessment=None, due_at=None)

    def test_blank_optional_assessment_is_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_nonconformity_risk(risk_level="medium", risk_assessment="   ", due_at=None)
        self.assertEqual(ctx.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
