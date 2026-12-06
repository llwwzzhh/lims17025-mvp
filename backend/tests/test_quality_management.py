"""Schema validation tests for ISO/IEC 17025 audit and management review."""
import unittest
import pytest
from datetime import datetime, timedelta, timezone
from pydantic import ValidationError
from app.schemas_quality_management import AuditCreate, AuditComplete, ManagementReviewCreate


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

    def test_audit_rejects_duplicate_roster_and_incomplete_checklist(self):
        start = datetime.now(timezone.utc)
        base = {
            "audit_code": "IA-TEST-02", "title": "独立实验室体系审核",
            "scope": "光电耦合器样品接收、检测、数据处理和报告活动",
            "criteria": "ISO/IEC 17025:2017及受控程序文件",
            "audit_type": "system", "planned_start": start,
            "planned_end": start + timedelta(days=1), "lead_auditor_id": 10,
            "auditor_ids": [11, 12],
            "checklist": [{"clause": "7.5", "topic": "技术记录"}],
        }
        AuditCreate(**base)
        with self.assertRaises(ValidationError):
            AuditCreate(**{**base, "auditor_ids": [11, 11]})
        with self.assertRaises(ValidationError):
            AuditCreate(**{**base, "checklist": [{"clause": "7.5", "topic": ""}]})

    def test_audit_findings_require_unique_codes_and_objective_evidence(self):
        valid = {
            "finding_code": "IA-01", "classification": "minor_nc",
            "requirement": "ISO/IEC 17025 clause 7.5",
            "objective_evidence": "抽查记录缺少原始仪器文件索引",
            "description": "技术记录未能完整追溯原始数据",
        }
        AuditComplete(findings=[valid], conclusion="已完成审核，所有发现项均已记录并安排跟踪处理。")
        with self.assertRaises(ValidationError):
            AuditComplete(findings=[{**valid, "objective_evidence": " "}], conclusion="已完成审核，所有发现项均已记录并安排跟踪处理。")
        with self.assertRaises(ValidationError):
            AuditComplete(findings=[valid, valid], conclusion="已完成审核，所有发现项均已记录并安排跟踪处理。")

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



def test_internal_audit_approval_requires_nc_findings_to_be_converted_and_linked():
    from fastapi import HTTPException
    from app.api.quality_management import _validate_audit_findings_have_nc_links

    findings = [
        {"finding_code": "IA-01", "classification": "minor_nc"},
        {"finding_code": "IA-02", "classification": "major_nc"},
        {"finding_code": "IA-03", "classification": "observation"},
    ]
    with pytest.raises(HTTPException) as exc:
        _validate_audit_findings_have_nc_links(findings, {"IA-01"})
    assert exc.value.status_code == 409
    assert "IA-02" in str(exc.value.detail)
    _validate_audit_findings_have_nc_links(findings, {"IA-01", "IA-02"})


def test_internal_audit_without_nc_findings_needs_no_nc_conversion():
    from app.api.quality_management import _validate_audit_findings_have_nc_links

    _validate_audit_findings_have_nc_links(
        [{"finding_code": "IA-01", "classification": "observation"}], set()
    )
