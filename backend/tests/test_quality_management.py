"""Schema validation tests for ISO/IEC 17025 audit and management review."""
import unittest
import pytest
from datetime import datetime, timedelta, timezone
from pydantic import ValidationError
from app.schemas_quality_management import AuditCreate, ManagementReviewCreate


class QualityManagementSchemaTests(unittest.TestCase):
    def test_audit_rejects_invalid_period_and_self_auditor(self):
        start = datetime.now(timezone.utc)
        base = {
            "audit_code": "IA-TEST-01", "title": "独立实验室体系审核",
            "scope": "光电耦合器样品接收、检测、数据处理和报告活动",
            "criteria": "ISO/IEC 17025:2017及受控程序文件",
            "audit_type": "system", "planned_start": start,
            "planned_end": start + timedelta(days=1), "lead_auditor_id": 10,
            "auditor_ids": [11], "checklist": [{"clause": "7.5", "topic": "技术记录"}],
        }
        AuditCreate(**base)
        with self.assertRaises(ValidationError):
            AuditCreate(**{**base, "auditor_ids": [10]})
        with self.assertRaises(ValidationError):
            AuditCreate(**{**base, "planned_end": start - timedelta(hours=1)})

    def test_management_review_requires_inputs_outputs_and_action_items(self):
        now = datetime.now(timezone.utc)
        base = {
            "review_code": "MR-TEST-01", "review_date": now,
            "period_start": now - timedelta(days=365), "period_end": now,
            "participants": [10, 11], "inputs": {"audit": "审核结果"},
            "outputs": {"resources": "资源决策"},
            "action_items": [{"action": "完善方法验证", "owner_id": 11}],
            "conclusion": "管理体系总体适宜，需按计划推进检测方法验证和人员能力复评。",
        }
        ManagementReviewCreate(**base)
        with self.assertRaises(ValidationError):
            ManagementReviewCreate(**{**base, "inputs": {}})
        with self.assertRaises(ValidationError):
            ManagementReviewCreate(**{**base, "period_end": base["period_start"]})

if __name__ == "__main__":
    unittest.main()



def test_completed_internal_audit_findings_are_immutable_after_completion():
    from app.models.quality_management import InternalAudit, _protect_completed_internal_audit

    audit = InternalAudit(status="completed", findings=[{"finding_code": "IA-01"}])
    audit.findings = [{"finding_code": "IA-01"}, {"finding_code": "IA-02"}]
    with pytest.raises(ValueError, match="immutable"):
        _protect_completed_internal_audit(None, None, audit)


def test_completed_internal_audit_can_only_transition_to_approved_with_reviewer():
    from app.models.quality_management import InternalAudit, _protect_completed_internal_audit

    audit = InternalAudit()
    from sqlalchemy.orm.attributes import set_committed_value
    set_committed_value(audit, "status", "completed")
    audit.status = "approved"
    audit.approved_by = 22
    audit.approved_at = datetime.now(timezone.utc)
    _protect_completed_internal_audit(None, None, audit)


def test_approved_management_review_is_immutable():
    from app.models.quality_management import ManagementReview, _protect_approved_management_review

    review = ManagementReview(status="approved", outputs={"resources": "approved"})
    review.outputs = {"resources": "changed"}
    with pytest.raises(ValueError, match="immutable"):
        _protect_approved_management_review(None, None, review)
