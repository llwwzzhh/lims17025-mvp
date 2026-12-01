"""Quality gates for optocoupler nonconformity closure."""
import unittest

from fastapi import HTTPException

from app.api.quality import _validate_optocoupler_nc_transition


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

    def test_non_optocoupler_record_does_not_receive_specialized_gate(self):
        values = self.base()
        values["laboratory_optocoupler_test_record_id"] = None
        values["immediate_action"] = None
        _validate_optocoupler_nc_transition(**values)


if __name__ == "__main__":
    unittest.main()
