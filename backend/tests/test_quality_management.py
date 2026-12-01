"""Schema validation tests for ISO/IEC 17025 audit and management review."""
import unittest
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
