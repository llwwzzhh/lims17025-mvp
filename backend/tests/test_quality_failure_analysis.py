import unittest

from fastapi import HTTPException

from app.api.quality import _validate_optocoupler_nc_transition


class OptocouplerFailureAnalysisReadinessTests(unittest.TestCase):
    def validate(self, **overrides):
        values = {
            "target_status": "effectiveness_check",
            "immediate_action": "已隔离受影响样品并暂停相关检测",
            "root_cause": "输入电流偏差导致CTR测量结果持续偏低",
            "corrective_action": "修订测试接线检查步骤并完成相关人员再培训",
            "effectiveness_check": None,
            "created_by": 10,
            "actor_id": 11,
            "laboratory_optocoupler_test_record_id": 101,
        }
        values.update(overrides)
        _validate_optocoupler_nc_transition(**values)

    def test_meaningful_failure_analysis_can_advance_to_effectiveness_review(self):
        self.validate()

    def test_short_containment_action_is_rejected(self):
        with self.assertRaises(HTTPException) as context:
            self.validate(immediate_action="已隔离")
        self.assertEqual(context.exception.status_code, 422)

    def test_short_root_cause_is_rejected(self):
        with self.assertRaises(HTTPException) as context:
            self.validate(root_cause="设备问题")
        self.assertEqual(context.exception.status_code, 422)

    def test_short_corrective_action_is_rejected(self):
        with self.assertRaises(HTTPException) as context:
            self.validate(corrective_action="重新测试")
        self.assertEqual(context.exception.status_code, 422)

    def test_closed_nonconformity_still_requires_passed_independent_effectiveness_evidence(self):
        with self.assertRaises(HTTPException) as context:
            self.validate(
                target_status="closed",
                effectiveness_check="复核后确认措施有效",
                effectiveness_outcome="passed",
                effectiveness_evidence_reference="",
                effectiveness_verified_by=12,
            )
        self.assertEqual(context.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
