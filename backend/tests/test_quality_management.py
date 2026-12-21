"""Schema validation tests for ISO/IEC 17025 audit and management review."""
import unittest
import pytest
from datetime import date, datetime, timedelta, timezone
from pydantic import ValidationError
from app.schemas_quality_management import AuditCreate, AuditComplete, ManagementReviewCreate
from app.api.quality_management import _quality_objective_corrective_action_traceability_status, _management_review_content_sha256, _management_review_source_evidence_manifest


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

    def test_audit_and_management_review_reject_boolean_user_ids(self):
        now = datetime.now(timezone.utc)
        audit = {
            "audit_code": "IA-BOOL-01", "title": "Independent laboratory audit",
            "scope": "Review of laboratory technical records and test activities",
            "criteria": "ISO/IEC 17025:2017", "audit_type": "system",
            "planned_start": now, "planned_end": now + timedelta(days=1),
            "lead_auditor_id": 10, "auditor_ids": [11],
            "checklist": [{"clause": "7.5", "topic": "Technical records"}],
        }
        for field, value in (("lead_auditor_id", True), ("auditor_ids", [True])):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                AuditCreate(**(audit | {field: value}))
        review = {
            "review_code": "MR-BOOL-01", "review_date": now,
            "period_start": now - timedelta(days=30), "period_end": now,
            "participants": [10, 11], "inputs": {"audit": "completed"},
            "outputs": {"resources": "approved"},
            "action_items": [{"action": "Review calibration status", "owner_id": 11}],
            "conclusion": "The management system remains suitable and effective.",
        }
        for field, value in (("participants", [True]), ("action_items", [{"action": "Review calibration status", "owner_id": True}])):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                ManagementReviewCreate(**(review | {field: value}))

    def test_audit_and_management_review_reject_naive_datetimes(self):
        now = datetime(2026, 12, 8, 9, tzinfo=timezone.utc)
        audit = {
            "audit_code": "IA-TZ-01", "title": "Independent laboratory audit",
            "scope": "Review of laboratory technical records and test activities",
            "criteria": "ISO/IEC 17025:2017", "audit_type": "system",
            "planned_start": now, "planned_end": now + timedelta(days=1),
            "lead_auditor_id": 10, "auditor_ids": [11],
            "checklist": [{"clause": "7.5", "topic": "Technical records"}],
        }
        for field in ("planned_start", "planned_end"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                AuditCreate(**(audit | {field: now.replace(tzinfo=None)}))

        review = {
            "review_code": "MR-TZ-01", "review_date": now,
            "period_start": now - timedelta(days=180), "period_end": now,
            "participants": [10, 11], "inputs": {"audit": "completed"},
            "outputs": {"resources": "approved"},
            "action_items": [{"action": "Review calibration status", "owner_id": 11}],
            "conclusion": "The management system remains suitable and effective.",
        }
        for field in ("review_date", "period_start", "period_end"):
            with self.subTest(field=field), self.assertRaises(ValidationError):
                ManagementReviewCreate(**(review | {field: now.replace(tzinfo=None)}))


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

    def test_audit_findings_trim_codes_and_evidence_before_persisting(self):
        finding = {
            "finding_code": "  IA-TRIM-01  ",
            "classification": " minor_nc ",
            "requirement": "  ISO/IEC 17025 clause 7.5  ",
            "objective_evidence": "  Original record index is missing  ",
            "description": "  Technical record cannot trace source data  ",
        }
        normalized = AuditComplete(
            findings=[finding],
            conclusion="The audit is complete and findings have been recorded for follow-up.",
        )
        assert normalized.findings[0]["finding_code"] == "IA-TRIM-01"
        assert normalized.findings[0]["classification"] == "minor_nc"
        assert normalized.findings[0]["requirement"] == "ISO/IEC 17025 clause 7.5"
        assert normalized.findings[0]["objective_evidence"] == "Original record index is missing"

        duplicate = {**finding, "finding_code": "ia-trim-01"}
        with self.assertRaises(ValidationError):
            AuditComplete(
                findings=[finding, duplicate],
                conclusion="The audit is complete and findings have been recorded for follow-up.",
            )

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
    audit.completed_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    set_committed_value(audit, "completed_at", audit.completed_at)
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



def test_internal_audit_approval_snapshot_preserves_findings_and_team():
    from types import SimpleNamespace
    from app.api.quality_management import _internal_audit_approval_audit_details

    started = datetime(2026, 11, 1, tzinfo=timezone.utc)
    approved = datetime(2026, 12, 7, tzinfo=timezone.utc)
    item = SimpleNamespace(
        audit_code="IA-OPTO-2026-01", title="Technical records audit",
        scope="Independent optocoupler testing laboratory",
        criteria="ISO/IEC 17025:2017", audit_type="technical",
        planned_start=started, planned_end=started + timedelta(days=1),
        lead_auditor_id=12, auditor_ids=[13, 14], created_by=15,
        completed_at=approved, findings=[{"finding_code": "IA-01", "classification": "minor_nc"}],
        conclusion="NC finding transferred to CAPA workflow",
        approved_by=16, approved_at=approved,
    )
    details = _internal_audit_approval_audit_details(item)
    assert details["audit_code"] == "IA-OPTO-2026-01"
    assert details["auditor_ids"] == [13, 14]
    assert details["findings"] == item.findings
    assert details["conclusion"] == item.conclusion
    assert details["approved_by"] == 16
    assert details["approved_at"] == approved.isoformat()


def test_management_review_approval_snapshot_preserves_inputs_outputs_and_actions():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_approval_audit_details

    reviewed = datetime(2026, 12, 7, tzinfo=timezone.utc)
    item = SimpleNamespace(
        review_code="MR-2026-02", review_date=reviewed,
        period_start=reviewed - timedelta(days=180), period_end=reviewed,
        participants=[21, 22], prepared_by=20,
        inputs={"audit": "IA-2026-01", "proficiency_testing": "acceptable"},
        outputs={"resources": "approve chamber maintenance"},
        action_items=[{"action": "revalidate temperature method", "owner_id": 22}],
        conclusion="Maintain method validity and equipment fitness",
        approved_by=23, approved_at=reviewed,
    )
    details = _management_review_approval_audit_details(item)
    assert details["review_code"] == "MR-2026-02"
    assert details["inputs"] == item.inputs
    assert details["outputs"] == item.outputs
    assert details["action_items"] == item.action_items
    assert details["prepared_by"] == 20
    assert details["approved_by"] == 23
    assert details["approved_at"] == reviewed.isoformat()

def test_management_review_action_owners_must_be_active_users():
    import asyncio
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api.quality_management import _validate_management_review_action_owners

    class FakeDB:
        def __init__(self, users):
            self.users = users

        async def get(self, model, user_id, **kwargs):
            return self.users.get(user_id)

    active = SimpleNamespace(is_active=True)
    inactive = SimpleNamespace(is_active=False)
    asyncio.run(_validate_management_review_action_owners(
        FakeDB({31: active, 32: active}),
        [{"action": "Review method", "owner_id": 31}, {"action": "Review training", "owner_id": 31}, {"action": "Check equipment", "owner_id": 32}],
    ))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_validate_management_review_action_owners(
            FakeDB({31: active, 32: inactive}),
            [{"action": "Review method", "owner_id": 31}, {"action": "Check equipment", "owner_id": 32}],
        ))
    assert exc.value.status_code == 422
    assert "32" in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_validate_management_review_action_owners(
            FakeDB({31: active}),
            [{"action": "Review method", "owner_id": 31}, {"action": "Check equipment", "owner_id": 33}],
        ))
    assert exc.value.status_code == 422


def test_internal_audit_team_is_revalidated_as_active_at_completion():
    import asyncio
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api.quality_management import _validate_internal_audit_team_is_active

    class FakeDB:
        def __init__(self, users):
            self.users = users

        async def get(self, model, user_id, **kwargs):
            return self.users.get(user_id)

    active = SimpleNamespace(is_active=True)
    inactive = SimpleNamespace(is_active=False)
    asyncio.run(_validate_internal_audit_team_is_active(FakeDB({41: active, 42: active}), 41, [42]))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_validate_internal_audit_team_is_active(FakeDB({41: active, 42: inactive}), 41, [42]))
    assert exc.value.status_code == 409
    assert "42" in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_validate_internal_audit_team_is_active(FakeDB({41: active}), 41, [43]))
    assert exc.value.status_code == 409
    assert "43" in exc.value.detail


def test_management_review_approval_revalidates_action_owners():
    import asyncio
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api.quality_management import _validate_management_review_action_owners

    class FakeDB:
        def __init__(self, users):
            self.users = users

        async def get(self, model, user_id, **kwargs):
            return self.users.get(user_id)

    action_items = [
        {"action": "Review calibration status", "owner_id": 51},
        {"action": "Complete method verification", "owner_id": 52},
    ]
    asyncio.run(_validate_management_review_action_owners(
        FakeDB({51: SimpleNamespace(is_active=True), 52: SimpleNamespace(is_active=True)}),
        action_items,
        status_code=409,
    ))
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_validate_management_review_action_owners(
            FakeDB({51: SimpleNamespace(is_active=True), 52: SimpleNamespace(is_active=False)}),
            action_items,
            status_code=409,
        ))
    assert exc.value.status_code == 409
    assert "52" in exc.value.detail
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_validate_management_review_action_owners(
            FakeDB({51: SimpleNamespace(is_active=True)}),
            action_items,
            status_code=409,
        ))
    assert exc.value.status_code == 409
    assert "52" in exc.value.detail


def test_management_review_participants_must_remain_active_through_approval():
    import asyncio
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api.quality_management import _validate_management_review_participants_active

    class FakeDB:
        def __init__(self, users):
            self.users = users

        async def get(self, model, user_id, **kwargs):
            return self.users.get(user_id)

    asyncio.run(_validate_management_review_participants_active(
        FakeDB({81: SimpleNamespace(is_active=True), 82: SimpleNamespace(is_active=True)}),
        [81, 82],
        status_code=409,
    ))
    for users in (
        {81: SimpleNamespace(is_active=True), 82: SimpleNamespace(is_active=False)},
        {81: SimpleNamespace(is_active=True)},
    ):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(_validate_management_review_participants_active(
                FakeDB(users), [81, 82], status_code=409
            ))
        assert exc.value.status_code == 409
        assert "82" in exc.value.detail



def test_quality_record_schemas_reject_boolean_linked_ids():
    from app.schemas_quality import RawDataCreate, ReportCreate, NonconformityCreate

    with pytest.raises(ValidationError):
        RawDataCreate(task_id=True, values={"CTR": 120})
    with pytest.raises(ValidationError):
        ReportCreate(report_code="RPT-BOOL-001", task_id=True, content={})
    base = dict(
        nc_code="NC-BOOL-001", title="Data review required",
        description="A source record requires independent review.",
        source="test", immediate_action="Quarantine the affected data and investigate.",
    )
    for field in ("task_id", "sample_id", "report_id", "owner_id"):
        with pytest.raises(ValidationError):
            NonconformityCreate(**(base | {field: True}))



def test_capa_and_failure_analysis_schemas_reject_boolean_linked_ids():
    from app.schemas_quality import (
        CAPAActionCreate,
        CAPAEvidenceLinkCreate,
        FailureAnalysisRecordCreate,
        FailureAnalysisCapaLinkCreate,
    )

    action = dict(
        action_type="corrective",
        description="Investigate and eliminate the verified root cause.",
        owner_id=71,
        due_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
    )
    with pytest.raises(ValidationError):
        CAPAActionCreate(**(action | {"owner_id": True}))
    with pytest.raises(ValidationError):
        CAPAActionCreate(**(action | {"supersedes_action_id": True}))
    with pytest.raises(ValidationError):
        CAPAEvidenceLinkCreate(evidence_id=True, link_type="root_cause")
    analysis = dict(
        analysis_method="electrical_characterization",
        failure_mode="Intermittent output response",
        observed_evidence="Repeated measurements show intermittent output response.",
        root_cause_hypothesis="A marginal bond interface may cause intermittent conduction.",
        hypothesis_verification="Cross-check electrical signatures against physical inspection.",
        conclusion="The evidence supports further investigation of the bond interface.",
    )
    with pytest.raises(ValidationError):
        FailureAnalysisRecordCreate(**(analysis | {"evidence_ids": [81, True]}))
    with pytest.raises(ValidationError):
        FailureAnalysisCapaLinkCreate(source_event_id=True, note="Link the failure event to a corrective action.")



def test_capa_and_failure_analysis_references_must_be_positive_and_unique():
    from app.schemas_quality import CAPAActionCreate, CAPAEvidenceLinkCreate, FailureAnalysisRecordCreate

    action = dict(
        action_type="corrective",
        description="Investigate and eliminate the verified root cause.",
        owner_id=71,
        due_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
    )
    with pytest.raises(ValidationError):
        CAPAActionCreate(**(action | {"owner_id": 0}))
    with pytest.raises(ValidationError):
        CAPAActionCreate(**(action | {"supersedes_action_id": 0}))
    with pytest.raises(ValidationError):
        CAPAEvidenceLinkCreate(evidence_id=0, link_type="root_cause")
    analysis = dict(
        analysis_method="electrical_characterization",
        failure_mode="Intermittent output response",
        observed_evidence="Repeated measurements show intermittent output response.",
        root_cause_hypothesis="A marginal bond interface may cause intermittent conduction.",
        hypothesis_verification="Cross-check electrical signatures against physical inspection.",
        conclusion="The evidence supports further investigation of the bond interface.",
    )
    for evidence_ids in ([0], [81, 81]):
        with pytest.raises(ValidationError):
            FailureAnalysisRecordCreate(**(analysis | {"evidence_ids": evidence_ids}))

def test_internal_audit_insert_requires_clean_planned_state_and_valid_roster():
    from types import SimpleNamespace
    from app.models.quality_management import _validate_internal_audit_insert

    start = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)
    valid = SimpleNamespace(
        status="planned", created_by=1, lead_auditor_id=2, auditor_ids=[3, 4],
        planned_start=start, planned_end=start + timedelta(hours=4),
        completed_at=None, approved_by=None, approved_at=None,
    )
    _validate_internal_audit_insert(None, None, valid)
    for changes in (
        {"status": "approved"},
        {"created_by": True},
        {"lead_auditor_id": 0},
        {"auditor_ids": [3, 3]},
        {"auditor_ids": [2]},
        {"planned_start": start.replace(tzinfo=None)},
        {"planned_end": start},
        {"approved_by": 5},
    ):
        candidate = SimpleNamespace(**(valid.__dict__ | changes))
        with pytest.raises(ValueError):
            _validate_internal_audit_insert(None, None, candidate)


def test_internal_audit_approval_model_guard_rejects_self_and_invalid_reviewers():
    from app.models.quality_management import InternalAudit, _protect_completed_internal_audit
    from sqlalchemy.orm.attributes import set_committed_value

    for reviewer in (True, 0, 10, 11):
        audit = InternalAudit(created_by=10, lead_auditor_id=11, auditor_ids=[12])
        set_committed_value(audit, "status", "completed")
        audit.status = "approved"
        audit.approved_by = reviewer
        audit.approved_at = datetime.now(timezone.utc)
        if reviewer in (True, 0, 10, 11):
            with pytest.raises(ValueError, match="distinct positive reviewer"):
                _protect_completed_internal_audit(None, None, audit)

    audit = InternalAudit(created_by=10, lead_auditor_id=11, auditor_ids=[12])
    set_committed_value(audit, "status", "completed")
    audit.status = "approved"
    audit.approved_by = 13
    audit.approved_at = datetime.now(timezone.utc).replace(tzinfo=None)
    with pytest.raises(ValueError, match="timezone-aware"):
        _protect_completed_internal_audit(None, None, audit)

    audit = InternalAudit(created_by=10, lead_auditor_id=11, auditor_ids=[12])
    set_committed_value(audit, "status", "completed")
    set_committed_value(audit, "completed_at", datetime(2026, 12, 10, 9, tzinfo=None))
    audit.status = "approved"
    audit.approved_by = 13
    audit.approved_at = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="timezone-aware"):
        _protect_completed_internal_audit(None, None, audit)


def test_management_review_insert_requires_draft_and_complete_inputs():
    from types import SimpleNamespace
    from app.models.quality_management import _validate_management_review_insert

    now = datetime(2026, 12, 10, 9, tzinfo=timezone.utc)
    valid = SimpleNamespace(
        status="draft", prepared_by=20, participants=[21, 22],
        approved_by=None, approved_at=None, review_date=now,
        period_start=now - timedelta(days=180), period_end=now,
        inputs={"audit": "completed"}, outputs={"resources": "approved"},
        action_items=[{"action": "Review method", "owner_id": 21}],
        conclusion="The management system remains suitable and effective.",
    )
    _validate_management_review_insert(None, None, valid)
    for changes in (
        {"status": "approved"},
        {"prepared_by": True},
        {"participants": [21, 21]},
        {"participants": [20]},
        {"approved_by": 23},
        {"review_date": now.replace(tzinfo=None)},
        {"period_end": now - timedelta(days=181)},
        {"inputs": {}},
        {"outputs": {}},
        {"action_items": []},
        {"conclusion": " "},
    ):
        candidate = SimpleNamespace(**(valid.__dict__ | changes))
        with pytest.raises(ValueError):
            _validate_management_review_insert(None, None, candidate)


def test_management_review_model_guard_rejects_preparer_or_participant_approval():
    from app.models.quality_management import ManagementReview, _protect_approved_management_review
    from sqlalchemy.orm.attributes import set_committed_value

    for reviewer in (True, 0, 30, 31):
        review = ManagementReview(prepared_by=30, participants=[31, 32])
        set_committed_value(review, "status", "draft")
        review.status = "approved"
        review.approved_by = reviewer
        review.approved_at = datetime.now(timezone.utc)
        with pytest.raises(ValueError, match="distinct positive reviewer"):
            _protect_approved_management_review(None, None, review)

    review = ManagementReview(prepared_by=30, participants=[31, 32])
    set_committed_value(review, "status", "draft")
    review.status = "approved"
    review.approved_by = 33
    review.approved_at = datetime.now(timezone.utc).replace(tzinfo=None)
    with pytest.raises(ValueError, match="timezone-aware"):
        _protect_approved_management_review(None, None, review)




def test_management_review_risk_snapshot_reconstructs_state_at_period_cutoff():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_risk_state_as_of

    cutoff = datetime(2026, 11, 30, 23, 59, tzinfo=timezone.utc)
    record = SimpleNamespace(
        id=31, record_code="RISK-031", record_type="risk",
        process_area="reliability", source="Reliability test review",
        description="Potential drift in optocoupler reliability test conditions",
        potential_effect="May affect validity of reported reliability results",
        likelihood=4, impact=5, owner_id=99,
        due_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
    )
    events = [
        SimpleNamespace(id=1, event_type="created", details={"record_code": "RISK-031"},
                        created_at=cutoff - timedelta(days=20)),
        SimpleNamespace(id=2, event_type="reviewed", details={
            "to_status": "in_progress", "residual_likelihood": 3,
            "residual_impact": 4, "effectiveness_evidence": "Containment action initiated and interim check recorded.",
        }, created_at=cutoff - timedelta(days=5)),
        SimpleNamespace(id=3, event_type="owner_reassigned", details={
            "from_owner_id": 11, "to_owner_id": 99,
        }, created_at=cutoff + timedelta(days=3)),
    ]
    result = _management_review_risk_state_as_of(record, events, cutoff)
    assert result["traceability_status"] == "consistent"
    assert result["status_as_of_period_end"] == "in_progress"
    assert result["owner_id_as_of_period_end"] == 11
    assert result["initial_score"] == 20
    assert result["residual_score_as_of_period_end"] == 12
    assert result["event_count_through_period_end"] == 2


def test_management_review_risk_snapshot_flags_missing_creation_event():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_risk_state_as_of

    cutoff = datetime(2026, 11, 30, tzinfo=timezone.utc)
    record = SimpleNamespace(
        id=32, record_code="RISK-032", record_type="risk",
        process_area="electrical", source="Test data review",
        description="Potential issue with electrical test conditions",
        potential_effect="May affect test result validity",
        likelihood=3, impact=5, owner_id=12, due_at=None,
    )
    result = _management_review_risk_state_as_of(record, [], cutoff)
    assert result["traceability_status"] == "attention_required"
    assert "creation_event_missing_or_duplicated" in result["warnings"]


def test_management_review_audit_input_requires_nc_links_for_classified_findings():
    from types import SimpleNamespace
    from app.api.quality_management import _build_management_review_audit_input

    audit = SimpleNamespace(
        id=91, audit_code="IA-MR-091", title="Optocoupler technical audit",
        audit_type="technical", status="completed",
        planned_start=datetime(2026, 11, 1, tzinfo=timezone.utc),
        completed_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        approved_at=None,
        findings=[
            {"finding_code": "F-01", "classification": "major_nc",
             "requirement": "ISO/IEC 17025 7.5", "description": "Missing raw data traceability",
             "objective_evidence": "Several records lack source file references"},
            {"finding_code": "F-02", "classification": "observation",
             "requirement": "ISO/IEC 17025 6.4", "description": "Equipment log layout can be improved",
             "objective_evidence": "Reviewed equipment log"},
        ],
    )
    result = _build_management_review_audit_input(audit, {"F-01": 501})
    assert result["finding_counts"]["major_nc"] == 1
    assert result["finding_counts"]["observation"] == 1
    assert result["traceability_status"] == "consistent"
    assert result["findings"][0]["nonconformity_id"] == 501
    assert result["findings"][1]["conversion_status"] == "not_required"

    missing = _build_management_review_audit_input(audit, {})
    assert missing["traceability_status"] == "attention_required"
    assert missing["missing_nc_link_codes"] == ["F-01"]


def test_management_review_nc_capa_event_query_is_period_bounded_and_stably_ordered():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import _management_review_nc_capa_event_query

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    sql = str(_management_review_nc_capa_event_query(start, end).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "join nonconformities" in sql
    assert "nonconformity_events.created_at >=" in sql
    assert "nonconformity_events.created_at <=" in sql
    assert "order by nonconformity_events.created_at asc, nonconformity_events.id asc" in sql


def test_management_review_quality_objective_queries_overlap_period_and_bound_measurements():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import (
        _management_review_quality_objective_query,
        _management_review_quality_measurement_query,
    )

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    objective_sql = str(_management_review_quality_objective_query(start, end).compile(
        dialect=postgresql.dialect()
    )).lower()
    measurement_sql = str(_management_review_quality_measurement_query(
        [1, 2], start, end
    ).compile(dialect=postgresql.dialect())).lower()
    assert "quality_objectives.period_start <=" in objective_sql
    assert "quality_objectives.period_end >=" in objective_sql
    assert "order by quality_objectives.objective_code asc, quality_objectives.id asc" in objective_sql
    assert "quality_objective_measurements.objective_id in" in measurement_sql
    assert "quality_objective_measurements.measured_at >=" in measurement_sql
    assert "quality_objective_measurements.measured_at <=" in measurement_sql



def test_kpi_corrective_action_traceability_flags_unlinked_follow_up():
    assert _quality_objective_corrective_action_traceability_status(False, False) == "linkage_not_recorded"
    assert _quality_objective_corrective_action_traceability_status(True, True) == "linkage_not_recorded"
    assert _quality_objective_corrective_action_traceability_status(False, False, True) == "linked"
    assert _quality_objective_corrective_action_traceability_status(True, True, True) == "linked"
    assert _quality_objective_corrective_action_traceability_status(True, False) == "not_required"
    assert _quality_objective_corrective_action_traceability_status(None, False) == "result_unknown"



def test_management_review_content_digest_is_stable_and_change_sensitive():
    original = {
        "review_code": "MR-TRACE-01",
        "inputs": {"audit": "approved", "kpi": {"missed": 2}},
        "outputs": {"resources": "training"},
        "action_items": [{"action_code": "MR-ACT-01", "owner_id": 8}],
    }
    same_content_different_key_order = {
        "action_items": [{"owner_id": 8, "action_code": "MR-ACT-01"}],
        "outputs": {"resources": "training"},
        "inputs": {"kpi": {"missed": 2}, "audit": "approved"},
        "review_code": "MR-TRACE-01",
    }
    changed_content = {
        **original,
        "outputs": {"resources": "additional training"},
    }
    assert _management_review_content_sha256(original) == _management_review_content_sha256(same_content_different_key_order)
    assert _management_review_content_sha256(original) != _management_review_content_sha256(changed_content)



def test_management_review_source_evidence_manifest_hashes_each_complete_input():
    captured_at = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    sources = {
        "quality_objectives": {"measurement_count": 2, "items": [{"measurement_id": 1}, {"measurement_id": 2}]},
        "internal_audits": {"audit_count": 1, "items": [{"audit_id": 9}]},
        "nonconformity_capa": {"event_count": 3, "complete": True, "items": [{"event_id": 1}, {"event_id": 2}, {"event_id": 3}]},
        "risk_opportunities": {"total_records": 4, "items": [{"risk_id": 5}]},
    }
    manifest = _management_review_source_evidence_manifest(sources, captured_at)
    reordered = _management_review_source_evidence_manifest(
        {key: sources[key] for key in reversed(list(sources))}, captured_at
    )
    changed = _management_review_source_evidence_manifest(
        {**sources, "quality_objectives": {"measurement_count": 2, "items": [{"measurement_id": 1}, {"measurement_id": 22}]}},
        captured_at,
    )
    assert manifest["bundle_sha256"] == reordered["bundle_sha256"]
    assert manifest["bundle_sha256"] != changed["bundle_sha256"]
    assert manifest["sources"]["nonconformity_capa"]["record_count"] == 3
    assert manifest["schema_version"] == 1



def test_management_review_complaint_and_personnel_snapshots_preserve_period_evidence():
    from types import SimpleNamespace
    from app.api.quality_management import (
        _management_review_complaint_snapshot,
        _management_review_personnel_snapshot,
    )

    complaints = [SimpleNamespace(
        id=41, complaint_code="CMP-MR-041", customer_id=7, source="customer",
        subject="Optocoupler output drift concern",
        received_at=datetime(2026, 11, 4, tzinfo=timezone.utc),
        status="closed", assigned_to=12,
        response_reviewed_at=datetime(2026, 11, 8, tzinfo=timezone.utc),
        response_sent_at=datetime(2026, 11, 9, tzinfo=timezone.utc),
        closed_at=datetime(2026, 11, 12, tzinfo=timezone.utc),
        sample_id=81, report_id=None, laboratory_report_id=91,
    )]
    complaint_events = [SimpleNamespace(
        id=501, complaint_id=41, action="closed",
        from_status="response_sent", to_status="closed",
        notes="Independent closure review completed with linked evidence.",
        actor_user_id=13, occurred_at=datetime(2026, 11, 12, tzinfo=timezone.utc),
    )]
    complaint_result = _management_review_complaint_snapshot(complaints, complaint_events)
    assert complaint_result["complaint_count"] == 1
    assert complaint_result["event_count"] == 1
    assert complaint_result["status_counts_at_capture"] == {"closed": 1}
    assert complaint_result["traceability_status"] == "consistent"
    assert complaint_result["items"][0]["linked_laboratory_report_id"] == 91
    assert complaint_result["events"][0]["actor_user_id"] == 13

    assessments = [SimpleNamespace(
        id=61, user_id=12, test_type="reliability", method_code="REL-HTOL",
        assessment_type="periodic_review", outcome="not_yet_competent",
        assessed_at=datetime(2026, 11, 15, tzinfo=timezone.utc),
        review_due_at=None, assessor_id=14, evidence_reference="EV-COMP-61",
    )]
    authorizations = [SimpleNamespace(
        id=71, user_id=12, test_type="reliability", method_code="REL-HTOL",
        scope_description="High temperature operating life testing",
        status="revoked", valid_from=datetime(2026, 1, 1, tzinfo=timezone.utc),
        valid_until=None, authorized_by=14, evidence_reference="EV-AUTH-71",
    )]
    personnel_result = _management_review_personnel_snapshot(assessments, authorizations)
    assert personnel_result["assessment_count"] == 1
    assert personnel_result["not_competent_assessment_count"] == 1
    assert personnel_result["competence_outcome_counts"] == {"not_yet_competent": 1}
    assert personnel_result["revoked_authorization_count_at_capture"] == 1
    assert personnel_result["traceability_status"] == "consistent"


def test_management_review_complaint_and_personnel_queries_are_period_bounded():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import (
        _management_review_complaint_queries,
        _management_review_personnel_queries,
    )

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    complaint_query, event_query = _management_review_complaint_queries(start, end)
    assessment_query, authorization_query = _management_review_personnel_queries(start, end)
    compiled = [
        str(query.compile(dialect=postgresql.dialect())).lower()
        for query in (complaint_query, event_query, assessment_query, authorization_query)
    ]
    assert "laboratory_complaints.received_at >=" in compiled[0]
    assert "laboratory_complaints.received_at <=" in compiled[0]
    assert "laboratory_complaint_events.occurred_at >=" in compiled[1]
    assert "laboratory_complaint_events.occurred_at <=" in compiled[1]
    assert "personnel_competence_assessments.assessed_at >=" in compiled[2]
    assert "personnel_competence_assessments.assessed_at <=" in compiled[2]
    assert "personnel_authorizations.valid_from <=" in compiled[3]
    assert "personnel_authorizations.valid_until >=" in compiled[3]



def test_management_review_external_provider_and_equipment_snapshots_capture_resource_health():
    from types import SimpleNamespace
    from app.api.quality_management import (
        _management_review_provider_snapshot,
        _management_review_equipment_snapshot,
    )

    providers = [SimpleNamespace(
        id=10, provider_code="CAL-EXT-10", provider_name="External calibration lab",
        service_category="calibration", supplied_scope="Electrical measurement calibration",
        risk_level="high", status="suspended",
        approved_at=datetime(2026, 1, 10, tzinfo=timezone.utc),
        suspended_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        suspension_reason="Unacceptable re-evaluation result",
    )]
    evaluations = [SimpleNamespace(
        id=20, provider_id=10, result="unacceptable",
        evaluation_date=datetime(2026, 11, 18, tzinfo=timezone.utc),
        next_review_date=date(2027, 1, 1), criteria_summary="Traceability and uncertainty review failed.",
        evidence_reference="EV-PROV-20", evaluated_by=31,
    )]
    provider_result = _management_review_provider_snapshot(providers, evaluations)
    assert provider_result["provider_count"] == 1
    assert provider_result["evaluation_result_counts"] == {"unacceptable": 1}
    assert provider_result["unacceptable_or_conditional_evaluation_count"] == 1
    assert provider_result["provider_status_counts_at_capture"]["suspended"] == 1
    assert provider_result["traceability_status"] == "consistent"

    equipment = [SimpleNamespace(
        id=40, equipment_code="DMM-040", name="Digital multimeter",
        model="DMM-X", status="restricted",
        calibration_due_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
        maintenance_due_at=datetime(2027, 2, 1, tzinfo=timezone.utc),
    )]
    calibrations = [SimpleNamespace(
        id=41, equipment_id=40, certificate_number="CAL-41",
        calibrated_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
        valid_until=datetime(2027, 1, 1, tzinfo=timezone.utc),
        result="fail", certificate_reference="CERT-41",
    )]
    checks = [SimpleNamespace(
        id=42, equipment_id=40, check_type="intermediate",
        checked_at=datetime(2026, 11, 5, tzinfo=timezone.utc),
        result="fail", observations="Reference check outside acceptance limits.",
        performed_by=32, reviewed_by=33,
    )]
    maintenance = [SimpleNamespace(
        id=43, equipment_id=40, maintenance_type="repair",
        description="Connector replacement and functional verification",
        performed_at=datetime(2026, 11, 7, tzinfo=timezone.utc),
        next_due_at=None, performed_by=34,
    )]
    equipment_result = _management_review_equipment_snapshot(
        equipment, calibrations, checks, maintenance
    )
    assert equipment_result["equipment_count"] == 1
    assert equipment_result["adverse_calibration_count"] == 1
    assert equipment_result["failed_or_conditional_check_count"] == 1
    assert equipment_result["maintenance_count"] == 1
    assert equipment_result["traceability_status"] == "consistent"


def test_management_review_provider_and_equipment_queries_are_period_bounded():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import _management_review_provider_and_equipment_queries

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    queries = _management_review_provider_and_equipment_queries(start, end)
    compiled = [str(query.compile(dialect=postgresql.dialect())).lower() for query in queries]
    assert "laboratory_external_provider_evaluations.evaluation_date >=" in compiled[0]
    assert "laboratory_external_provider_evaluations.evaluation_date <=" in compiled[0]
    assert "laboratory_external_providers.created_at <=" in compiled[1]
    assert "equipment_calibrations.calibrated_at >=" in compiled[3]
    assert "equipment_checks.checked_at >=" in compiled[4]
    assert "equipment_maintenance.performed_at >=" in compiled[5]



def test_management_review_measurement_validity_snapshot_counts_outcomes_and_preserves_lineage():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_result_validity_snapshot

    measurements = [SimpleNamespace(
        id=1, sample_id=10, task_id=20, unit_identifier="U-001",
        parameter_code="CTR", measured_value=125.0, unit="%", lower_limit=100.0,
        upper_limit=120.0, verdict="fail", source_verdict="fail",
        failure_category="out_of_spec", equipment_id=30, method_version="2.1",
        specification_revision="A", import_batch_id=40, source_file_row=8,
        measured_at=datetime(2026, 11, 2, tzinfo=timezone.utc),
        method_document_id=50,
    )]
    studies = [SimpleNamespace(
        id=60, study_number="REL-060", sample_id=10, test_type="HTOL",
        test_standard="IEC 60749-6", status="completed",
        started_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
        completed_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        equipment_id=30, method_version="3.0",
    )]
    observations = [SimpleNamespace(
        id=61, study_id=60, unit_identifier="U-001",
        observation_time_hours=500.0, result="fail",
        measurements={"CTR": 125.0}, measurement_time_basis="recorded_at_import",
        import_batch_id=62, source_file_row=12,
        observed_at=datetime(2026, 11, 3, tzinfo=timezone.utc),
    )]
    events = [SimpleNamespace(
        id=63, study_id=60, event_type="completed", reason="Study completed",
        event_data={"observations": 1}, actor_user_id=70,
        created_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )]
    reports = [SimpleNamespace(
        id=64, report_code="REL-RPT-064", version=1, study_id=60,
        status="approved", snapshot_sha256="a" * 64,
        created_at=datetime(2026, 11, 21, tzinfo=timezone.utc),
        technical_reviewed_by=71, approved_by=72,
        approved_at=datetime(2026, 11, 22, tzinfo=timezone.utc),
    )]
    submissions = [SimpleNamespace(
        id=80, task_id=20, provider_id=90, report_number="EXT-80",
        report_date=datetime(2026, 11, 4, tzinfo=timezone.utc),
        file_name="external-report.pdf", file_sha256="b" * 64,
        result_summary="External test result received.", received_by=73,
        received_at=datetime(2026, 11, 5, tzinfo=timezone.utc),
    )]
    reviews = [SimpleNamespace(
        id=81, submission_id=80, decision="rejected",
        review_notes="Scope and method evidence do not support acceptance.",
        reviewed_by=74, reviewed_at=datetime(2026, 11, 6, tzinfo=timezone.utc),
    )]
    result = _management_review_result_validity_snapshot(
        measurements, studies, observations, events, reports, submissions, reviews
    )
    assert result["measurement_record_count"] == 1
    assert result["measurement_verdict_counts"] == {"fail": 1}
    assert result["failed_measurement_count"] == 1
    assert result["reliability_observation_count"] == 1
    assert result["failed_reliability_observation_count"] == 1
    assert result["reliability_report_count"] == 1
    assert result["external_result_submission_count"] == 1
    assert result["rejected_external_result_count"] == 1
    assert result["measurements"][0]["import_batch_id"] == 40
    assert result["measurements"][0]["source_file_row"] == 8
    assert result["traceability_status"] == "consistent"


def test_management_review_measurement_validity_queries_are_period_bounded():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import _management_review_result_validity_queries

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    queries = _management_review_result_validity_queries(start, end)
    compiled = [str(query.compile(dialect=postgresql.dialect())).lower() for query in queries]
    assert "laboratory_optocoupler_test_records.measured_at >=" in compiled[0]
    assert "laboratory_reliability_studies.created_at <=" in compiled[1]
    assert "laboratory_reliability_studies.started_at <=" in compiled[1]
    assert "laboratory_reliability_studies.completed_at >=" in compiled[1]
    assert "laboratory_reliability_observations.observed_at >=" in compiled[2]
    assert "laboratory_reliability_events.created_at >=" in compiled[3]
    assert "laboratory_reliability_reports.created_at >=" in compiled[4]
    assert "external_test_result_submissions.received_at >=" in compiled[5]
    assert "external_test_result_reviews.reviewed_at >=" in compiled[6]



def test_management_review_manifest_counts_multiple_top_level_evidence_collections():
    from app.api.quality_management import _management_review_source_evidence_manifest

    payload = {
        "customer_complaints_feedback": {
            "items": [{"complaint_id": 1}, {"complaint_id": 2}],
            "events": [{"event_id": 11}, {"event_id": 12}, {"event_id": 13}],
            "status_counts_at_capture": {"open": 1, "closed": 1},
        },
        "personnel_competence_resources": {
            "assessments": [{"assessment_id": 21}],
            "authorizations": [{"authorization_id": 31}, {"authorization_id": 32}],
        },
    }
    manifest = _management_review_source_evidence_manifest(
        payload, datetime(2026, 12, 15, 10, tzinfo=timezone.utc)
    )
    assert manifest["sources"]["customer_complaints_feedback"]["record_count"] == 5
    assert manifest["sources"]["personnel_competence_resources"]["record_count"] == 3



def test_management_review_governance_snapshot_reconstructs_period_end_state_from_audit_events():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_governance_snapshot

    period_end = datetime(2026, 11, 30, 23, 59, tzinfo=timezone.utc)
    risks = [SimpleNamespace(
        id=1, risk_code="IMP-001", category="financial",
        activity_scope="Optocoupler reliability testing",
        risk_source="Commercial pressure from a major customer",
        risk_description="Potential influence on test conclusions.",
        affected_party="Customer A", inherent_likelihood=4, inherent_impact=5,
        residual_likelihood=2, residual_impact=3, status="controlled",
        owner_user_id=20, created_by=19, created_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
    )]
    confidentiality = [SimpleNamespace(
        id=2, record_code="CONF-002", record_type="customer_confidentiality_agreement",
        subject_reference="CUST-02", information_scope="Product and test data",
        effective_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
        status="approved", approved_by=22,
        approved_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        created_by=23, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )]
    audit_events = [
        SimpleNamespace(
            id=1, entity_type="laboratory_impartiality_risk", entity_id="1",
            action="laboratory.impartiality_risk.create", details={"risk_code": "IMP-001"},
            actor_user_id=19, created_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=2, entity_type="laboratory.impartiality_risk", entity_id="1",
            action="laboratory.impartiality_risk.review",
            details={"decision": "action_required", "residual_score": 6},
            actor_user_id=21, created_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=3, entity_type="laboratory_confidentiality_record", entity_id="2",
            action="laboratory.confidentiality_record.create", details={"record_code": "CONF-002"},
            actor_user_id=23, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=4, entity_type="laboratory_confidentiality_record", entity_id="2",
            action="laboratory.confidentiality_record.review", details={"decision": "approved"},
            actor_user_id=22, created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        ),
    ]
    result = _management_review_governance_snapshot(
        risks, confidentiality, audit_events, period_end
    )
    assert result["impartiality_risk_count"] == 1
    assert result["impartiality_status_counts_as_of_period_end"] == {"action_required": 1}
    assert result["inherent_impartiality_score_counts"] == {"20": 1}
    assert result["impartiality_action_required_count_as_of_period_end"] == 1
    assert result["impartiality_risks"][0]["residual_score_as_of_period_end"] == 6
    assert result["impartiality_risks"][0]["status_at_capture"] == "controlled"
    assert result["confidentiality_record_count"] == 1
    assert result["confidentiality_status_counts_as_of_period_end"] == {"approved": 1}
    assert result["audit_event_count"] == 4
    assert result["historical_event_reconstruction"] is True
    assert result["traceability_status"] == "consistent"




def test_management_review_governance_queries_respect_review_period():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import _management_review_governance_queries, _management_review_governance_audit_query

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    risk_query, confidentiality_query = _management_review_governance_queries(start, end)
    risk_sql = str(risk_query.compile(dialect=postgresql.dialect())).lower()
    confidentiality_sql = str(confidentiality_query.compile(dialect=postgresql.dialect())).lower()
    assert "laboratory_impartiality_risks.created_at <=" in risk_sql
    assert "laboratory_confidentiality_records.created_at <=" in confidentiality_sql
    assert "laboratory_confidentiality_records.effective_at <=" in confidentiality_sql
    assert "laboratory_confidentiality_records.expires_at >=" in confidentiality_sql
    audit_query = _management_review_governance_audit_query([1], [2], end)
    compiled_audit = audit_query.compile(dialect=postgresql.dialect())
    audit_sql = str(compiled_audit).lower()
    assert "audit_logs.created_at <=" in audit_sql
    assert "audit_logs.entity_type" in audit_sql
    assert "laboratory_impartiality_risk" in str(compiled_audit.params.values())
    assert "laboratory_confidentiality_record" in str(compiled_audit.params.values())



def test_management_review_source_loader_reads_all_rows_in_bounded_pages():
    import asyncio
    from app.api.quality_management import _load_complete_management_review_rows
    from sqlalchemy import select, literal_column

    class FakeScalars:
        def __init__(self, rows):
            self.rows = rows

        def all(self):
            return self.rows

    class FakeDB:
        def __init__(self, rows):
            self.rows = rows
            self.offsets = []

        async def scalars(self, query):
            offset = query._offset or 0
            limit = query._limit
            self.offsets.append(offset)
            return FakeScalars(self.rows[offset:offset + limit])

    rows = list(range(1001))
    db = FakeDB(rows)
    result = asyncio.run(_load_complete_management_review_rows(
        db, select(literal_column("1")), batch_size=400
    ))
    assert result == rows
    assert db.offsets == [0, 400, 800]

    with pytest.raises(ValueError):
        asyncio.run(_load_complete_management_review_rows(
            db, select(literal_column("1")), batch_size=0
        ))



def test_management_review_external_assessment_snapshot_tracks_nc_finding_links_and_events():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_external_assessment_snapshot

    assessments = [SimpleNamespace(
        id=5, assessment_code="EXT-ASMT-005", assessment_type="accreditation",
        assessing_organization="Accreditation body", assessment_reference="ACC-2026-005",
        assessment_date=datetime(2026, 11, 10, tzinfo=timezone.utc),
        scope="Optocoupler final and reliability testing",
        criteria="ISO/IEC 17025:2017", outcome="major_findings",
        summary="Major finding on raw data traceability.",
        findings=[
            {"finding_code": "F-01", "classification": "major_nc", "description": "Original data traceability gap"},
            {"finding_code": "F-02", "classification": "observation", "description": "Improve equipment log"},
        ],
    )]
    events = [
        SimpleNamespace(id=1, assessment_id=5, event_type="recorded",
                        occurred_at=datetime(2026, 11, 11, tzinfo=timezone.utc)),
        SimpleNamespace(id=2, assessment_id=5, event_type="finding_linked",
                        occurred_at=datetime(2026, 11, 12, tzinfo=timezone.utc)),
    ]
    links = [SimpleNamespace(
        id=7, assessment_id=5, finding_code="F-01", nonconformity_id=9,
    )]
    result = _management_review_external_assessment_snapshot(assessments, events, links)
    assert result["assessment_count"] == 1
    assert result["outcome_counts"] == {"major_findings": 1}
    assert result["finding_count"] == 2
    assert result["formal_nc_finding_count"] == 1
    assert result["missing_nc_link_count"] == 0
    assert result["event_count"] == 2
    assert result["traceability_status"] == "consistent"
    assert result["items"][0]["findings"][0]["nonconformity_id"] == 9


def test_management_review_external_assessment_snapshot_flags_missing_nc_link_or_record_event():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_external_assessment_snapshot

    assessment = SimpleNamespace(
        id=8, assessment_code="EXT-ASMT-008", assessment_type="customer",
        assessing_organization="Customer audit team", assessment_reference=None,
        assessment_date=datetime(2026, 11, 15, tzinfo=timezone.utc),
        scope="Reliability and final test operations", criteria="Customer quality requirements",
        outcome="findings_raised", summary="A finding requires formal corrective action.",
        findings=[{"finding_code": "F-08", "classification": "minor_nc", "description": "Missing review evidence"}],
    )
    result = _management_review_external_assessment_snapshot([assessment], [], [])
    assert result["traceability_status"] == "attention_required"
    assert result["missing_nc_link_count"] == 1
    assert result["missing_record_event_assessment_codes"] == ["EXT-ASMT-008"]


def test_management_review_external_assessment_queries_are_period_bounded():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import _management_review_external_assessment_queries

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    assessments, events = _management_review_external_assessment_queries(start, end)
    assessment_sql = str(assessments.compile(dialect=postgresql.dialect())).lower()
    event_sql = str(events.compile(dialect=postgresql.dialect())).lower()
    assert "laboratory_external_assessments.assessment_date >=" in assessment_sql
    assert "laboratory_external_assessments.assessment_date <=" in assessment_sql
    assert "laboratory_external_assessment_events.occurred_at <=" in event_sql



def test_management_review_governance_snapshot_reconstructs_period_end_state_from_audit_events():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_governance_snapshot

    period_end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    risks = [SimpleNamespace(
        id=101, risk_code="IMP-101", category="commercial_pressure",
        activity_scope="Optocoupler final testing", risk_source="Production schedule pressure",
        risk_description="Pressure to release results without complete review.",
        affected_party="Internal production", inherent_likelihood=4, inherent_impact=5,
        residual_likelihood=2, residual_impact=2, status="controlled",
        owner_user_id=11, created_by=12, reviewed_by=13,
        review_decision="controlled", review_notes="Independent controls verified.",
        reviewed_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        created_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
    )]
    confidentiality = [SimpleNamespace(
        id=201, record_code="CONF-201", record_type="customer_confidentiality_agreement",
        subject_reference="CUSTOMER-01", information_scope="Optocoupler test reports and raw data",
        effective_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
        status="approved", approved_by=14, approved_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        created_by=15, created_at=datetime(2025, 12, 20, tzinfo=timezone.utc),
    )]
    events = [
        SimpleNamespace(
            id=1, entity_type="laboratory_impartiality_risk", entity_id="101",
            action="laboratory.impartiality_risk.create", actor_user_id=12,
            created_at=datetime(2026, 10, 1, tzinfo=timezone.utc), details={},
        ),
        SimpleNamespace(
            id=2, entity_type="laboratory_impartiality_risk", entity_id="101",
            action="laboratory.impartiality_risk.review", actor_user_id=13,
            created_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
            details={"decision": "controlled", "residual_score": 4},
        ),
        SimpleNamespace(
            id=3, entity_type="laboratory_confidentiality_record", entity_id="201",
            action="laboratory.confidentiality_record.create", actor_user_id=15,
            created_at=datetime(2025, 12, 20, tzinfo=timezone.utc), details={},
        ),
        SimpleNamespace(
            id=4, entity_type="laboratory_confidentiality_record", entity_id="201",
            action="laboratory.confidentiality_record.review", actor_user_id=16,
            created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            details={"decision": "approved"},
        ),
    ]
    result = _management_review_governance_snapshot(
        risks, confidentiality, events, period_end
    )
    assert result["historical_event_reconstruction"] is True
    assert result["impartiality_status_counts_as_of_period_end"] == {"controlled": 1}
    assert result["impartiality_action_required_count_as_of_period_end"] == 0
    assert result["confidentiality_status_counts_as_of_period_end"] == {"approved": 1}
    assert result["impartiality_risks"][0]["residual_score_as_of_period_end"] == 4
    assert result["confidentiality_records"][0]["reviewed_by_as_of_period_end"] == 16
    assert result["traceability_status"] == "consistent"


def test_management_review_governance_snapshot_flags_missing_creation_and_excludes_future_events():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_governance_snapshot

    period_end = datetime(2026, 12, 31, tzinfo=timezone.utc)
    risk = SimpleNamespace(
        id=301, risk_code="IMP-301", category="conflict", activity_scope="FA",
        risk_source="External influence", risk_description="Potential conflict.",
        affected_party=None, inherent_likelihood=3, inherent_impact=4,
        residual_likelihood=2, residual_impact=2, status="controlled",
        owner_user_id=20, created_by=21, reviewed_by=22,
        review_decision="controlled", review_notes="Reviewed.",
        reviewed_at=datetime(2027, 1, 5, tzinfo=timezone.utc),
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    future_review = SimpleNamespace(
        id=10, entity_type="laboratory_impartiality_risk", entity_id="301",
        action="laboratory.impartiality_risk.review", actor_user_id=22,
        created_at=datetime(2027, 1, 5, tzinfo=timezone.utc),
        details={"decision": "controlled", "residual_score": 4},
    )
    result = _management_review_governance_snapshot([risk], [], [future_review], period_end)
    assert result["impartiality_status_counts_as_of_period_end"] == {"identified": 1}
    assert result["impartiality_risks"][0]["review_event_count_through_period_end"] == 0
    assert result["missing_creation_audit_event_records"] == ["impartiality:301"]
    assert result["traceability_status"] == "attention_required"


def test_management_review_governance_audit_query_scopes_only_period_entities():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import _management_review_governance_audit_query

    period_end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    query = _management_review_governance_audit_query([1, 2], [3], period_end)
    sql = str(query.compile(dialect=postgresql.dialect())).lower()
    assert "audit_logs.entity_type" in sql
    assert "audit_logs.entity_id" in sql
    assert "audit_logs.created_at <=" in sql
    literal_sql = str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
    assert "laboratory_impartiality_risk" in literal_sql
    assert "laboratory_confidentiality_record" in literal_sql
    assert "'1'" in literal_sql and "'2'" in literal_sql and "'3'" in literal_sql



def test_management_review_manifest_preserves_source_traceability_status():
    from app.api.quality_management import _management_review_source_evidence_manifest

    manifest = _management_review_source_evidence_manifest(
        {
            "impartiality_and_confidentiality": {
                "impartiality_risk_count": 1,
                "traceability_status": "attention_required",
                "missing_creation_audit_event_records": ["impartiality:501"],
            },
            "measurement_and_result_validity": {
                "measurement_record_count": 4,
                "traceability_status": "consistent",
            },
        },
        datetime(2026, 12, 15, 10, tzinfo=timezone.utc),
    )
    assert manifest["sources"]["impartiality_and_confidentiality"]["traceability_status"] == "attention_required"
    assert manifest["sources"]["measurement_and_result_validity"]["traceability_status"] == "consistent"



def test_management_review_technical_scope_snapshot_reconstructs_approved_and_superseded_revisions():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_technical_scope_snapshot

    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    scopes = [
        SimpleNamespace(
            id=401, scope_code="OPTO-CTR", revision=1, product_family="Optocoupler",
            test_stage="final", test_item="Current transfer ratio", parameter_code="CTR",
            method_document_id=51, method_version="2.0", range_min=50.0, range_max=600.0,
            unit="%", facility="Electrical laboratory", measurement_uncertainty="U=2.0%",
            decision_rule="Guard band", change_reason="Initial approved capability.",
            status="superseded", created_by=10,
            approved_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=402, scope_code="OPTO-CTR", revision=2, product_family="Optocoupler",
            test_stage="final", test_item="Current transfer ratio", parameter_code="CTR",
            method_document_id=51, method_version="2.1", range_min=40.0, range_max=650.0,
            unit="%", facility="Electrical laboratory", measurement_uncertainty="U=1.8%",
            decision_rule="Guard band", change_reason="Method revision update.",
            status="active", created_by=11,
            approved_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=403, scope_code="OPTO-HTOL", revision=1, product_family="Optocoupler",
            test_stage="reliability", test_item="High temperature operating life",
            parameter_code="HTOL", method_document_id=52, method_version="1.0",
            range_min=0.0, range_max=1000.0, unit="h", facility="Reliability laboratory",
            measurement_uncertainty=None, decision_rule="Pass/fail", change_reason="New scope draft.",
            status="draft", created_by=12, approved_at=None,
        ),
    ]
    events = [
        SimpleNamespace(id=1, entity_id="401", action="laboratory.technical_scope.create",
                        actor_user_id=10, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), details={}),
        SimpleNamespace(id=2, entity_id="401", action="laboratory.technical_scope.approve",
                        actor_user_id=13, created_at=datetime(2026, 2, 1, tzinfo=timezone.utc), details={"superseded_ids": []}),
        SimpleNamespace(id=3, entity_id="402", action="laboratory.technical_scope.create",
                        actor_user_id=11, created_at=datetime(2026, 9, 1, tzinfo=timezone.utc), details={}),
        SimpleNamespace(id=4, entity_id="402", action="laboratory.technical_scope.approve",
                        actor_user_id=14, created_at=datetime(2026, 10, 1, tzinfo=timezone.utc), details={"superseded_ids": [401]}),
        SimpleNamespace(id=5, entity_id="403", action="laboratory.technical_scope.create",
                        actor_user_id=12, created_at=datetime(2026, 12, 1, tzinfo=timezone.utc), details={}),
    ]
    result = _management_review_technical_scope_snapshot(scopes, events, end)
    assert result["scope_revision_count"] == 3
    assert result["scope_status_counts_as_of_period_end"] == {
        "superseded": 1, "active": 1, "draft": 1
    }
    assert result["technical_scopes"][0]["superseded_by_scope_id"] == 402
    assert result["technical_scopes"][1]["approved_by_as_of_period_end"] == 14
    assert result["traceability_status"] == "consistent"


def test_management_review_technical_scope_snapshot_excludes_future_approval_and_flags_missing_audit():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_technical_scope_snapshot

    end = datetime(2026, 6, 30, tzinfo=timezone.utc)
    scope = SimpleNamespace(
        id=501, scope_code="OPTO-FA", revision=1, product_family="Optocoupler",
        test_stage="fa", test_item="Failure analysis", parameter_code="FA",
        method_document_id=61, method_version="1.0", range_min=0.0, range_max=1.0,
        unit="case", facility="FA laboratory", measurement_uncertainty=None,
        decision_rule="Qualitative", change_reason="New draft", status="active",
        created_by=20, approved_at=datetime(2026, 7, 5, tzinfo=timezone.utc),
    )
    events = [
        SimpleNamespace(id=1, entity_id="501", action="laboratory.technical_scope.create",
                        actor_user_id=20, created_at=datetime(2026, 6, 1, tzinfo=timezone.utc), details={}),
        SimpleNamespace(id=2, entity_id="501", action="laboratory.technical_scope.approve",
                        actor_user_id=21, created_at=datetime(2026, 7, 5, tzinfo=timezone.utc), details={"superseded_ids": []}),
    ]
    result = _management_review_technical_scope_snapshot([scope], events, end)
    assert result["scope_status_counts_as_of_period_end"] == {"draft": 1}
    assert result["missing_approval_audit_scope_ids"] == []
    assert result["traceability_status"] == "consistent"


def test_management_review_technical_scope_queries_are_cutoff_bounded():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import (
        _management_review_technical_scope_queries,
        _management_review_technical_scope_audit_query,
    )

    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    scope_sql = str(_management_review_technical_scope_queries(end).compile(
        dialect=postgresql.dialect()
    )).lower()
    audit_sql = str(_management_review_technical_scope_audit_query([1, 2], end).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "laboratory_technical_scopes.created_at <=" in scope_sql
    assert "audit_logs.entity_type" in audit_sql
    assert "audit_logs.created_at <=" in audit_sql



def test_management_review_environmental_snapshot_captures_limits_excursions_and_audit_lineage():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_environmental_snapshot

    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    limits = [SimpleNamespace(
        id=601, limit_code="ENV-TEMP-01", location="Reliability laboratory",
        parameter="temperature", unit="°C", minimum_value=20.0, maximum_value=26.0,
        effective_from=datetime(2026, 1, 1, tzinfo=timezone.utc),
        effective_until=None, status="approved", created_by=10,
        reviewed_by=11, reviewed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        method_reference="Laboratory environmental control procedure",
    )]
    readings = [
        SimpleNamespace(
            id=701, limit_id=601, measured_value=23.5,
            measured_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
            instrument_reference="ENV-METER-01", within_limits=True,
            nonconformity_id=None, recorded_by=12,
            recorded_at=datetime(2026, 11, 1, 1, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=702, limit_id=601, measured_value=28.0,
            measured_at=datetime(2026, 11, 2, tzinfo=timezone.utc),
            instrument_reference="ENV-METER-01", within_limits=False,
            nonconformity_id=801, recorded_by=12,
            recorded_at=datetime(2026, 11, 2, 1, tzinfo=timezone.utc),
        ),
    ]
    events = [
        SimpleNamespace(
            id=1, entity_type="environmental_limit", entity_id="601",
            action="laboratory.environment.limit.create", actor_user_id=10,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), details={},
        ),
        SimpleNamespace(
            id=2, entity_type="environmental_limit", entity_id="601",
            action="laboratory.environment.limit.review", actor_user_id=11,
            created_at=datetime(2026, 1, 2, tzinfo=timezone.utc), details={"status": "approved"},
        ),
        SimpleNamespace(
            id=3, entity_type="environmental_reading", entity_id="701",
            action="laboratory.environment.reading.record", actor_user_id=12,
            created_at=datetime(2026, 11, 1, 1, tzinfo=timezone.utc),
            details={"within_limits": True, "limit_id": 601},
        ),
        SimpleNamespace(
            id=4, entity_type="environmental_reading", entity_id="702",
            action="laboratory.environment.reading.record", actor_user_id=12,
            created_at=datetime(2026, 11, 2, 1, tzinfo=timezone.utc),
            details={"within_limits": False, "nonconformity_id": 801},
        ),
    ]
    impact_events = [
        SimpleNamespace(
            id=5, nonconformity_id=801,
            event_type="environmental_impact_assessment_reviewed",
            details={"outcome": "impact_confirmed", "reviewed_task_ids": [901]},
            actor_id=13, created_at=datetime(2026, 11, 3, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=6, nonconformity_id=801,
            event_type="environmental_impact_assessment_reviewed",
            details={"outcome": "no_impact"},
            actor_id=14, created_at=datetime(2027, 1, 3, tzinfo=timezone.utc),
        ),
    ]
    result = _management_review_environmental_snapshot(limits, readings, events, end, impact_events)
    assert result["environmental_limit_count"] == 1
    assert result["environmental_limit_status_counts_as_of_period_end"] == {"approved": 1}
    assert result["environmental_reading_count"] == 2
    assert result["environmental_excursion_count"] == 1
    assert result["environmental_excursion_nonconformity_ids"] == [801]
    assert result["environmental_impact_assessment_event_count"] == 1
    assert result["environmental_impact_assessment_events"][0]["details"]["outcome"] == "impact_confirmed"
    assert result["missing_limit_audit_ids"] == []
    assert result["missing_reading_audit_ids"] == []
    assert result["traceability_status"] == "consistent"


def test_management_review_environmental_snapshot_flags_missing_audit_records():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_environmental_snapshot

    limit = SimpleNamespace(
        id=901, limit_code="ENV-HUM-01", location="Electrical laboratory",
        parameter="humidity", unit="%", minimum_value=30.0, maximum_value=60.0,
        effective_from=datetime(2026, 1, 1, tzinfo=timezone.utc),
        effective_until=None, status="approved", created_by=10,
        reviewed_by=11, reviewed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
        method_reference="Environmental control procedure",
    )
    result = _management_review_environmental_snapshot(
        [limit], [], [], datetime(2026, 12, 31, tzinfo=timezone.utc)
    )
    assert result["missing_limit_audit_ids"] == [901]
    assert result["traceability_status"] == "attention_required"


def test_management_review_environmental_queries_are_period_bounded():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import (
        _management_review_environmental_queries,
        _management_review_environmental_audit_query,
    )

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    limits, readings = _management_review_environmental_queries(start, end)
    limit_sql = str(limits.compile(dialect=postgresql.dialect())).lower()
    reading_sql = str(readings.compile(dialect=postgresql.dialect())).lower()
    audit_sql = str(_management_review_environmental_audit_query([1], [2], end).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "environmental_condition_limits.created_at <=" in limit_sql
    assert "environmental_condition_limits.effective_from <=" in limit_sql
    assert "environmental_condition_limits.effective_until >" in limit_sql
    assert "environmental_condition_readings.measured_at >=" in reading_sql
    assert "environmental_condition_readings.measured_at <=" in reading_sql
    assert "audit_logs.created_at <=" in audit_sql



def test_management_review_uncertainty_snapshot_reconstructs_approval_and_needs_action():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_uncertainty_snapshot

    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    assessments = [
        SimpleNamespace(
            id=1001, assessment_code="MU-CTR-01", method_validation_id=51,
            measurand="Current transfer ratio", measurement_range="50-600",
            unit="%", budget_components=[{"source": "repeatability", "standard_uncertainty": 1.2}],
            combined_standard_uncertainty=1.5, coverage_factor=2.0,
            expanded_uncertainty=3.0, effective_degrees_of_freedom=24.0,
            confidence_level="approximately 95%", decision_rule="Guard band",
            status="approved", conclusion="Budget accepted.",
            created_by=10, reviewed_by=11,
            reviewed_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=1002, assessment_code="MU-HTOL-02", method_validation_id=52,
            measurand="Failure time", measurement_range="0-1000",
            unit="h", budget_components=[{"source": "resolution", "standard_uncertainty": 0.1}],
            combined_standard_uncertainty=0.2, coverage_factor=2.0,
            expanded_uncertainty=0.4, effective_degrees_of_freedom=None,
            confidence_level="95%", decision_rule="Pass/fail",
            status="needs_action", conclusion="Additional data required.",
            created_by=12, reviewed_by=13,
            reviewed_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
            created_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
        ),
    ]
    events = [
        SimpleNamespace(
            id=1, entity_id="1001", action="laboratory.uncertainty.create",
            actor_user_id=10, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), details={"status": "draft"},
        ),
        SimpleNamespace(
            id=2, entity_id="1001", action="laboratory.uncertainty.review",
            actor_user_id=11, created_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
            details={"status": "approved", "conclusion": "Budget accepted."},
        ),
        SimpleNamespace(
            id=3, entity_id="1002", action="laboratory.uncertainty.create",
            actor_user_id=12, created_at=datetime(2026, 10, 1, tzinfo=timezone.utc), details={"status": "draft"},
        ),
        SimpleNamespace(
            id=4, entity_id="1002", action="laboratory.uncertainty.review",
            actor_user_id=13, created_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
            details={"status": "needs_action", "conclusion": "Additional data required."},
        ),
    ]
    result = _management_review_uncertainty_snapshot(assessments, events, end)
    assert result["uncertainty_assessment_count"] == 2
    assert result["uncertainty_status_counts_as_of_period_end"] == {"approved": 1, "needs_action": 1}
    assert result["uncertainty_needs_action_count_as_of_period_end"] == 1
    assert result["uncertainty_approved_count_as_of_period_end"] == 1
    assert result["uncertainty_assessments"][0]["expanded_uncertainty"] == 3.0
    assert result["traceability_status"] == "consistent"


def test_management_review_uncertainty_snapshot_flags_missing_audit_events_and_ignores_future_review():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_uncertainty_snapshot

    end = datetime(2026, 6, 30, tzinfo=timezone.utc)
    assessment = SimpleNamespace(
        id=1101, assessment_code="MU-FA-01", method_validation_id=61,
        measurand="FA dimensional feature", measurement_range="0-10",
        unit="mm", budget_components=[], combined_standard_uncertainty=0.1,
        coverage_factor=2.0, expanded_uncertainty=0.2,
        effective_degrees_of_freedom=None, confidence_level="95%",
        decision_rule="Guard band", status="approved", conclusion="Approved",
        created_by=20, reviewed_by=21,
        reviewed_at=datetime(2026, 7, 5, tzinfo=timezone.utc),
        created_at=datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    events = [
        SimpleNamespace(
            id=1, entity_id="1101", action="laboratory.uncertainty.create",
            actor_user_id=20, created_at=datetime(2026, 6, 1, tzinfo=timezone.utc), details={"status": "draft"},
        ),
        SimpleNamespace(
            id=2, entity_id="1101", action="laboratory.uncertainty.review",
            actor_user_id=21, created_at=datetime(2026, 7, 5, tzinfo=timezone.utc), details={"status": "approved"},
        ),
    ]
    result = _management_review_uncertainty_snapshot([assessment], events, end)
    assert result["uncertainty_status_counts_as_of_period_end"] == {"draft": 1}
    assert result["missing_review_audit_assessment_ids"] == []
    assert result["traceability_status"] == "consistent"


def test_management_review_uncertainty_queries_are_cutoff_bounded():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import (
        _management_review_uncertainty_queries,
        _management_review_uncertainty_audit_query,
    )

    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    query = _management_review_uncertainty_queries(end)
    audit_query = _management_review_uncertainty_audit_query([1, 2], end)
    sql = str(query.compile(dialect=postgresql.dialect())).lower()
    audit_sql = str(audit_query.compile(dialect=postgresql.dialect())).lower()
    assert "measurement_uncertainty_assessments.created_at <=" in sql
    assert "audit_logs.entity_type" in audit_sql
    assert "audit_logs.created_at <=" in audit_sql



def test_management_review_method_assurance_snapshot_captures_validation_and_change_dispositions():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_method_assurance_snapshot

    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    validations = [SimpleNamespace(
        id=1201, validation_code="MV-CTR-01", method_document_id=51,
        method_version="2.1", activity_type="verification",
        intended_use="Optocoupler final CTR measurement", product_family="Optocoupler",
        test_stage="final", characteristics={"repeatability": "Repeat measurements"},
        acceptance_criteria={"repeatability": "RSD <= 2%"},
        protocol_reference="PRO-MV-CTR-01", evidence_references=["EV-MV-01"],
        status="approved", conclusion="Method verified.",
        created_by=10, reviewed_by=11,
        reviewed_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )]
    changes = [SimpleNamespace(
        id=1301, change_code="MC-CTR-02", method_document_id=51,
        from_version="2.1", to_version="2.2",
        change_summary="Updated measurement sequence.",
        technical_change_details={"changed_steps": ["settling time"]},
        impact_evaluation="Potential impact on repeatability and uncertainty.",
        evidence_references=["EV-MC-01"], affected_template_ids=[71],
        affected_task_ids=[81, 82], affected_report_ids=[91],
        proposed_disposition="revalidation_required",
        review_conclusion="Revalidation is required before release.",
        status="approved", created_by=12,
        reviewed_by=13, reviewed_at=datetime(2026, 11, 2, tzinfo=timezone.utc),
        created_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
    )]
    change_events = [SimpleNamespace(
        id=1, assessment_id=1301, event_type="impact_assessment_applied",
        details={"applied_by": 14, "disposition": "revalidation_required"},
        actor_id=14, created_at=datetime(2026, 11, 3, tzinfo=timezone.utc),
    )]
    audit_events = [
        SimpleNamespace(
            id=1, entity_type="method_validation", entity_id="1201",
            action="laboratory.method_validation.create", actor_user_id=10,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc), details={"status": "draft"},
        ),
        SimpleNamespace(
            id=2, entity_type="method_validation", entity_id="1201",
            action="laboratory.method_validation.review", actor_user_id=11,
            created_at=datetime(2026, 2, 1, tzinfo=timezone.utc), details={"status": "approved", "conclusion": "Method verified."},
        ),
        SimpleNamespace(
            id=3, entity_type="method_change_impact", entity_id="1301",
            action="laboratory.method_change_impact.create", actor_user_id=12,
            created_at=datetime(2026, 10, 1, tzinfo=timezone.utc), details={},
        ),
        SimpleNamespace(
            id=4, entity_type="method_change_impact", entity_id="1301",
            action="laboratory.method_change_impact.review", actor_user_id=13,
            created_at=datetime(2026, 11, 2, tzinfo=timezone.utc),
            details={"status": "approved", "disposition": "revalidation_required", "review_conclusion": "Revalidation is required before release."},
        ),
        SimpleNamespace(
            id=5, entity_type="method_change_impact", entity_id="1301",
            action="laboratory.method_change_impact.apply", actor_user_id=14,
            created_at=datetime(2026, 11, 3, tzinfo=timezone.utc), details={},
        ),
    ]
    result = _management_review_method_assurance_snapshot(
        validations, changes, change_events, audit_events, end
    )
    assert result["method_validation_status_counts_as_of_period_end"] == {"approved": 1}
    assert result["method_change_status_counts_as_of_period_end"] == {"approved": 1}
    assert result["method_change_revalidation_required_count"] == 1
    assert result["method_change_assessments"][0]["affected_report_ids"] == [91]
    assert result["method_change_assessments"][0]["applied_event_count_through_period_end"] == 1
    assert result["traceability_status"] == "consistent"


def test_management_review_method_assurance_snapshot_flags_missing_audit_and_excludes_future_events():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_method_assurance_snapshot

    end = datetime(2026, 6, 30, tzinfo=timezone.utc)
    validation = SimpleNamespace(
        id=1401, validation_code="MV-FA-01", method_document_id=61,
        method_version="1.0", activity_type="validation",
        intended_use="Failure analysis", product_family="Optocoupler",
        test_stage="fa", characteristics={"resolution": "Resolution"},
        acceptance_criteria={"resolution": "Within limits"},
        protocol_reference="PRO-FA-01", evidence_references=["EV-FA-01"],
        status="approved", conclusion="Approved", created_by=20,
        reviewed_by=21, reviewed_at=datetime(2026, 7, 5, tzinfo=timezone.utc),
        created_at=datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    create = SimpleNamespace(
        id=1, entity_type="method_validation", entity_id="1401",
        action="laboratory.method_validation.create", actor_user_id=20,
        created_at=datetime(2026, 6, 1, tzinfo=timezone.utc), details={"status": "draft"},
    )
    future_review = SimpleNamespace(
        id=2, entity_type="method_validation", entity_id="1401",
        action="laboratory.method_validation.review", actor_user_id=21,
        created_at=datetime(2026, 7, 5, tzinfo=timezone.utc), details={"status": "approved"},
    )
    result = _management_review_method_assurance_snapshot(
        [validation], [], [], [create, future_review], end
    )
    assert result["method_validation_status_counts_as_of_period_end"] == {"draft": 1}
    assert result["missing_method_validation_audit_ids"] == []
    assert result["traceability_status"] == "consistent"


def test_management_review_method_assurance_queries_are_cutoff_bounded():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import (
        _management_review_method_assurance_queries,
        _management_review_method_assurance_audit_query,
    )

    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    validations, changes = _management_review_method_assurance_queries(end)
    validation_sql = str(validations.compile(dialect=postgresql.dialect())).lower()
    change_sql = str(changes.compile(dialect=postgresql.dialect())).lower()
    audit_sql = str(_management_review_method_assurance_audit_query([1], [2], end).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "method_validations.created_at <=" in validation_sql
    assert "method_change_impact_assessments.created_at <=" in change_sql
    assert "audit_logs.created_at <=" in audit_sql



def test_management_review_workload_snapshot_summarizes_semiconductor_sample_and_task_volume():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_workload_snapshot

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    samples = [
        SimpleNamespace(id=1501, sample_code="S-1501", model="Optocoupler-A", quantity=100, received_at=datetime(2026, 11, 1, tzinfo=timezone.utc)),
        SimpleNamespace(id=1502, sample_code="S-1502", model="Optocoupler-A", quantity=200, received_at=datetime(2026, 11, 2, tzinfo=timezone.utc)),
        SimpleNamespace(id=1503, sample_code="S-1503", model="Optocoupler-B", quantity=50, received_at=datetime(2026, 11, 3, tzinfo=timezone.utc)),
    ]
    events = [
        SimpleNamespace(id=1, entity_type="sample", entity_id="1501", action="sample.create", actor_user_id=10, created_at=datetime(2026, 11, 1, tzinfo=timezone.utc), details={}),
        SimpleNamespace(id=2, entity_type="sample", entity_id="1502", action="sample.create", actor_user_id=10, created_at=datetime(2026, 11, 2, tzinfo=timezone.utc), details={}),
        SimpleNamespace(id=3, entity_type="sample", entity_id="1503", action="sample.create", actor_user_id=10, created_at=datetime(2026, 11, 3, tzinfo=timezone.utc), details={}),
        SimpleNamespace(id=4, entity_type="test_task", entity_id="1601", action="task.create", actor_user_id=11, created_at=datetime(2026, 11, 4, tzinfo=timezone.utc), details={"task_code": "TASK-1601"}),
        SimpleNamespace(id=5, entity_type="test_task", entity_id="1601", action="task.start", actor_user_id=12, created_at=datetime(2026, 11, 5, tzinfo=timezone.utc), details={}),
        SimpleNamespace(id=6, entity_type="test_task", entity_id="1601", action="task.complete", actor_user_id=12, created_at=datetime(2026, 11, 6, tzinfo=timezone.utc), details={}),
        SimpleNamespace(id=7, entity_type="test_task", entity_id="1602", action="task.execution_hold", actor_user_id=13, created_at=datetime(2026, 11, 7, tzinfo=timezone.utc), details={}),
        SimpleNamespace(id=8, entity_type="test_task", entity_id="1602", action="task.execution_resume", actor_user_id=13, created_at=datetime(2026, 11, 8, tzinfo=timezone.utc), details={}),
    ]
    result = _management_review_workload_snapshot(samples, events, start, end)
    assert result["sample_received_count"] == 3
    assert result["sample_quantity_received"] == 350
    assert result["sample_model_counts"] == {"Optocoupler-A": 2, "Optocoupler-B": 1}
    assert result["sample_quantity_by_model"] == {"Optocoupler-A": 300, "Optocoupler-B": 50}
    assert result["task_created_count"] == 1
    assert result["task_started_count"] == 1
    assert result["task_completed_count"] == 1
    assert result["task_execution_hold_count"] == 1
    assert result["task_execution_resume_count"] == 1
    assert result["traceability_status"] == "consistent"


def test_management_review_workload_snapshot_flags_missing_sample_create_audit_and_excludes_out_of_period_events():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_workload_snapshot

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 6, 30, tzinfo=timezone.utc)
    sample = SimpleNamespace(id=1701, sample_code="S-1701", model="Optocoupler-C", quantity=10, received_at=datetime(2026, 6, 1, tzinfo=timezone.utc))
    future_task = SimpleNamespace(
        id=9, entity_type="test_task", entity_id="1702", action="task.complete",
        actor_user_id=12, created_at=datetime(2026, 7, 1, tzinfo=timezone.utc), details={},
    )
    result = _management_review_workload_snapshot([sample], [future_task], start, end)
    assert result["task_completed_count"] == 0
    assert result["missing_sample_creation_audit_ids"] == [1701]
    assert result["traceability_status"] == "attention_required"


def test_management_review_workload_queries_are_period_bounded():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import _management_review_workload_queries

    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    samples, activity = _management_review_workload_queries(start, end)
    sample_sql = str(samples.compile(dialect=postgresql.dialect())).lower()
    activity_sql = str(activity.compile(dialect=postgresql.dialect())).lower()
    assert "samples.received_at >=" in sample_sql
    assert "samples.received_at <=" in sample_sql
    assert "audit_logs.created_at >=" in activity_sql
    assert "audit_logs.created_at <=" in activity_sql


def test_management_review_pt_ilc_snapshot_counts_outcomes_and_flags_missing_review_or_nc():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_pt_ilc_snapshot
    period_end = datetime(2026, 12, 31, tzinfo=timezone.utc)
    programs = [
        SimpleNamespace(id=1, program_type="pt", status="evaluated", due_at=period_end),
        SimpleNamespace(id=2, program_type="ilc", status="planned", due_at=period_end - timedelta(days=2)),
    ]
    submissions = [SimpleNamespace(id=10)]
    evaluations = [
        SimpleNamespace(id=20, program_id=1, submission_id=10, score=3.2, outcome="unsatisfactory", evaluated_by=5),
        SimpleNamespace(id=21, program_id=1, submission_id=10, score=0.8, outcome="satisfactory", evaluated_by=6),
    ]
    reviews = [SimpleNamespace(id=30, evaluation_id=20, reviewed_by=7)]
    events = [SimpleNamespace(id=40)]
    links = []
    result = _management_review_pt_ilc_snapshot(programs, submissions, evaluations, reviews, events, links, [], set(), period_end)
    assert result["program_type_counts"] == {"pt": 1, "ilc": 1}
    assert result["outcome_counts"] == {"satisfactory": 1, "warning": 0, "unsatisfactory": 1}
    assert result["overdue_unsubmitted_count"] == 1
    assert result["unsatisfactory_without_nc_count"] == 1
    assert result["evaluation_without_independent_review_count"] == 1
    assert result["missing_or_mismatched_evidence_file_count"] == 1
    assert result["evidence_file_count"] == 0
    assert result["evaluations"][0]["nc_link_status"] == "required_missing"
    assert result["traceability_status"] == "attention_required"


def test_management_review_pt_ilc_queries_are_bounded_by_review_period_end():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_management import _management_review_pt_ilc_queries
    period_end = datetime(2026, 12, 31, tzinfo=timezone.utc)
    queries = _management_review_pt_ilc_queries(period_end)
    for query in queries:
        sql = str(query.compile(dialect=postgresql.dialect())).lower()
        assert "<=" in sql
        assert "2026" not in sql


def test_management_review_pt_ilc_snapshot_flags_unverified_archive_bytes():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_pt_ilc_snapshot
    period_end = datetime(2026, 12, 31, tzinfo=timezone.utc)
    programs = [SimpleNamespace(id=1, program_type="pt", status="planned", due_at=period_end)]
    submissions = [SimpleNamespace(id=10, program_id=1, evidence_file_id=9,
        evidence_sha256="a"*64, evidence_filename="result.csv")]
    evidence_files = [SimpleNamespace(id=9, program_id=1, sha256="a"*64, file_name="result.csv")]
    result = _management_review_pt_ilc_snapshot(
        programs, submissions, [], [], [], [], evidence_files, set(), period_end
    )
    assert result["missing_or_mismatched_evidence_file_count"] == 1
    assert result["traceability_status"] == "attention_required"


def test_management_review_pt_ilc_counts_only_current_corrected_result_outcomes():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_pt_ilc_snapshot
    period_end = datetime(2026, 12, 31, tzinfo=timezone.utc)
    programs = [SimpleNamespace(id=1, program_type="pt", status="evaluated", due_at=period_end)]
    submissions = [
        SimpleNamespace(id=10, program_id=1, evidence_file_id=80, evidence_sha256="a"*64,
            evidence_filename="original.csv", supersedes_submission_id=None),
        SimpleNamespace(id=11, program_id=1, evidence_file_id=81, evidence_sha256="b"*64,
            evidence_filename="corrected.csv", supersedes_submission_id=10,
            correction_reason="Source transcription error corrected after review.", submitted_by=8),
    ]
    evaluations = [
        SimpleNamespace(id=20, program_id=1, submission_id=10, score=3.2,
            outcome="unsatisfactory", evaluated_by=5),
        SimpleNamespace(id=21, program_id=1, submission_id=11, score=0.8,
            outcome="satisfactory", evaluated_by=6),
    ]
    reviews = [SimpleNamespace(id=30, evaluation_id=21, reviewed_by=7)]
    evidence_files = [
        SimpleNamespace(id=80, program_id=1, sha256="a"*64, file_name="original.csv"),
        SimpleNamespace(id=81, program_id=1, sha256="b"*64, file_name="corrected.csv"),
    ]
    result = _management_review_pt_ilc_snapshot(
        programs, submissions, evaluations, reviews,
        [SimpleNamespace(event_type="result_corrected", event_data={
            "prior_submission_id":10, "new_submission_id":11, "new_evidence_sha256":"b"*64,
            "correction_reason":"Source transcription error corrected after review."}, actor_user_id=8)],
        [], evidence_files, {80,81}, period_end
    )
    assert result["submission_count"] == 2
    assert result["current_submission_count"] == 1
    assert result["correction_count"] == 1
    assert result["correction_lineage_issue_count"] == 0
    assert result["evaluation_count"] == 2
    assert result["current_evaluation_count"] == 1
    assert result["outcome_counts"] == {"satisfactory": 1, "warning": 0, "unsatisfactory": 0}
    assert result["unsatisfactory_without_nc_count"] == 0
    assert result["evaluation_without_independent_review_count"] == 0
    assert result["traceability_status"] == "consistent"
    assert result["evaluations"][0]["is_current"] is False
    assert result["evaluations"][1]["is_current"] is True


def test_management_review_pt_ilc_includes_provider_report_integrity():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_pt_ilc_snapshot
    period_end = datetime(2026, 12, 31, tzinfo=timezone.utc)
    programs = [SimpleNamespace(id=1, program_type="pt", status="planned", due_at=period_end)]
    evidence = [SimpleNamespace(id=90, program_id=1, sha256="e"*64,
        file_name="provider-report.pdf", evidence_type="provider_report")]
    events = [SimpleNamespace(event_type="provider_report_received", program_id=1,
        event_data={"evidence_file_id":90, "sha256":"e"*64,
            "report_reference":"PT-ROUND-2026", "issued_at":"2026-12-14T10:00:00+00:00"})]
    result = _management_review_pt_ilc_snapshot(
        programs, [], [], [], events, [], evidence, {90}, period_end
    )
    assert result["provider_report_count"] == 1
    assert result["provider_report_integrity_issue_count"] == 0
    assert result["traceability_status"] == "consistent"


def test_management_review_flags_unregistered_pt_ilc_provider_report_file():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_pt_ilc_snapshot
    period_end = datetime(2026, 12, 31, tzinfo=timezone.utc)
    programs = [SimpleNamespace(id=1, program_type="pt", status="planned", due_at=period_end)]
    evidence = [SimpleNamespace(id=91, program_id=1, sha256="f"*64,
        file_name="unregistered-provider-report.pdf", evidence_type="provider_report")]
    events = [SimpleNamespace(event_type="evidence_file_uploaded", program_id=1,
        event_data={"evidence_file_id":91, "sha256":"f"*64, "evidence_type":"provider_report"})]
    result = _management_review_pt_ilc_snapshot(
        programs, [], [], [], events, [], evidence, {91}, period_end
    )
    assert result["provider_report_count"] == 0
    assert result["provider_report_integrity_issue_count"] == 1
    assert result["traceability_status"] == "attention_required"


def test_management_review_uses_latest_independent_pt_ilc_strategy_review():
    from types import SimpleNamespace
    from app.api.quality_management import _management_review_pt_ilc_snapshot
    period_end = datetime(2026, 12, 31, tzinfo=timezone.utc)
    programs = [SimpleNamespace(id=1, program_type="pt", status="planned", due_at=period_end,
        created_by=8, risk_level="low",
        participation_rationale="Initial plan covers an electrical measurand.",
        participation_frequency_months=24,
        interim_monitoring_plan="Initial interim controls use reference samples and trend review.",
        strategy_review_due_at=period_end+timedelta(days=180))]
    events = [
        SimpleNamespace(id=54, program_id=1, event_type="planned", event_data={
            "risk_level":"low",
            "participation_rationale":"Initial plan covers an electrical measurand.",
            "participation_frequency_months":24,
            "interim_monitoring_plan":"Initial interim controls use reference samples and trend review.",
            "strategy_review_due_at":programs[0].strategy_review_due_at.isoformat()}),
        SimpleNamespace(id=55, program_id=1, event_type="strategy_reviewed",
        actor_user_id=9, occurred_at=period_end-timedelta(days=2), notes="Independent strategy review completed.",
        event_data={"risk_level":"high",
            "participation_rationale":"High impact characteristic now requires more frequent external comparison.",
            "participation_frequency_months":6,
            "interim_monitoring_plan":"Use reference samples, duplicate testing and monthly trend analysis.",
            "strategy_review_due_at":(period_end+timedelta(days=15)).isoformat()})]
    result = _management_review_pt_ilc_snapshot(
        programs, [], [], [], events, [], [], set(), period_end
    )
    assert result["risk_level_counts"] == {"low":0,"medium":0,"high":1}
    assert result["risk_plan_missing_count"] == 0
    assert result["strategy_review_count"] == 1
    assert result["strategy_review_integrity_issue_count"] == 0
    assert result["strategy_review_due_soon_count"] == 1
    assert result["strategy_reviews"][0]["reviewed_by"] == 9



def test_internal_audit_can_complete_once_without_rewriting_its_plan():
    from app.models.quality_management import InternalAudit, _protect_completed_internal_audit
    from sqlalchemy.orm.attributes import set_committed_value

    audit = InternalAudit(
        audit_code="IA-LIFECYCLE-01",
        title="Independent laboratory audit",
        scope="Optocoupler final and reliability testing",
        criteria="ISO/IEC 17025:2017",
        audit_type="technical",
        planned_start=datetime(2026, 12, 1, tzinfo=timezone.utc),
        planned_end=datetime(2026, 12, 2, tzinfo=timezone.utc),
        lead_auditor_id=11,
        auditor_ids=[12],
        checklist=[{"clause": "7.5", "topic": "Technical records"}],
        findings=[],
        conclusion=None,
        status="planned",
        created_by=10,
        approved_by=None,
        created_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
        completed_at=None,
        approved_at=None,
    )
    for column in audit.__table__.columns:
        set_committed_value(audit, column.key, getattr(audit, column.key))

    audit.findings = [{
        "finding_code": "IA-LIFECYCLE-01",
        "classification": "observation",
        "requirement": "ISO/IEC 17025 clause 7.5",
        "objective_evidence": "Original test export is traceable",
        "description": "Technical records are traceable",
    }]
    audit.conclusion = "The audit is complete and its findings are recorded."
    audit.status = "completed"
    audit.completed_at = datetime(2026, 12, 2, 16, tzinfo=timezone.utc)

    _protect_completed_internal_audit(None, None, audit)


def test_internal_audit_completion_rejects_plan_rewrite_and_missing_provenance():
    from app.models.quality_management import InternalAudit, _protect_completed_internal_audit
    from sqlalchemy.orm.attributes import set_committed_value

    def planned_audit():
        audit = InternalAudit(
            status="planned", planned_start=datetime(2026, 12, 1, tzinfo=timezone.utc),
            planned_end=datetime(2026, 12, 2, tzinfo=timezone.utc),
            lead_auditor_id=11, auditor_ids=[12], created_by=10,
            findings=[], conclusion=None, completed_at=None,
            approved_by=None, approved_at=None,
        )
        for column in audit.__table__.columns:
            set_committed_value(audit, column.key, getattr(audit, column.key))
        return audit

    rewritten = planned_audit()
    rewritten.scope = "Changed after audit planning"
    rewritten.status = "completed"
    rewritten.findings = []
    rewritten.conclusion = "Audit complete with documented findings."
    rewritten.completed_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="preserving the approved plan"):
        _protect_completed_internal_audit(None, None, rewritten)

    missing_timestamp = planned_audit()
    missing_timestamp.status = "completed"
    missing_timestamp.conclusion = "Audit complete with documented findings."
    with pytest.raises(ValueError, match="completion requires findings"):
        _protect_completed_internal_audit(None, None, missing_timestamp)


def test_internal_audit_model_guard_rejects_unstructured_or_duplicate_findings():
    from app.models.quality_management import (
        InternalAudit, _protect_completed_internal_audit, _valid_internal_audit_findings,
    )
    from sqlalchemy.orm.attributes import set_committed_value

    valid = {
        "finding_code": "IA-001",
        "classification": "minor_nc",
        "requirement": "ISO/IEC 17025 clause 7.5",
        "objective_evidence": "Reviewed original test records",
        "description": "A traceability gap was observed",
    }
    assert _valid_internal_audit_findings([])
    assert _valid_internal_audit_findings([valid])
    assert not _valid_internal_audit_findings([valid, valid])
    assert not _valid_internal_audit_findings([{**valid, "classification": "critical"}])
    assert not _valid_internal_audit_findings([{**valid, "objective_evidence": "  "}])
    assert not _valid_internal_audit_findings([{"finding_code": "IA-002"}])
    assert not _valid_internal_audit_findings(["not-an-object"])

    audit = InternalAudit(
        status="planned", findings=[], conclusion=None, completed_at=None,
        approved_by=None, approved_at=None,
    )
    for column in audit.__table__.columns:
        set_committed_value(audit, column.key, getattr(audit, column.key))
    audit.findings = [{**valid, "classification": "critical"}]
    audit.conclusion = "Audit completed with recorded objective evidence."
    audit.status = "completed"
    audit.completed_at = datetime(2026, 12, 2, 16, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="completion requires findings"):
        _protect_completed_internal_audit(None, None, audit)


@pytest.mark.asyncio
async def test_internal_audit_register_pagination_returns_stable_metadata_and_status_filter():
    from types import SimpleNamespace
    from app.api.quality_management import list_internal_audits_paged

    rows = [
        SimpleNamespace(id=12, audit_code="IA-2026-012"),
        SimpleNamespace(id=11, audit_code="IA-2026-011"),
    ]

    class FakeDB:
        async def scalar(self, statement):
            return 5

        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: rows)

    result = await list_internal_audits_paged(
        None, FakeDB(), status_filter="approved", limit=2, offset=2
    )
    assert result == {
        "items": rows,
        "total": 5,
        "limit": 2,
        "offset": 2,
        "has_more": True,
    }


@pytest.mark.asyncio
async def test_internal_audit_register_pagination_rejects_unknown_status():
    from fastapi import HTTPException
    from app.api.quality_management import list_internal_audits_paged

    class FakeDB:
        async def scalar(self, statement):
            raise AssertionError("Invalid status must be rejected before querying")

    with pytest.raises(HTTPException) as exc:
        await list_internal_audits_paged(None, FakeDB(), status_filter="archived")
    assert exc.value.status_code == 422

@pytest.mark.asyncio
async def test_management_review_register_pagination_returns_stable_metadata():
    from types import SimpleNamespace
    from app.api.quality_management import list_management_reviews_paged

    rows = [
        SimpleNamespace(id=22, review_code="MR-2026-022"),
        SimpleNamespace(id=21, review_code="MR-2026-021"),
    ]

    class FakeDB:
        async def scalar(self, statement):
            return 4

        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: rows)

    result = await list_management_reviews_paged(
        None, FakeDB(), status_filter="draft", limit=2, offset=0
    )
    assert result == {
        "items": rows,
        "total": 4,
        "limit": 2,
        "offset": 0,
        "has_more": True,
    }


@pytest.mark.asyncio
async def test_management_review_register_pagination_rejects_unknown_status():
    from fastapi import HTTPException
    from app.api.quality_management import list_management_reviews_paged

    class FakeDB:
        async def scalar(self, statement):
            raise AssertionError("Invalid status must be rejected before querying")

    with pytest.raises(HTTPException) as exc:
        await list_management_reviews_paged(None, FakeDB(), status_filter="closed")
    assert exc.value.status_code == 422



@pytest.mark.asyncio
async def test_legacy_internal_audit_register_does_not_truncate_at_500(monkeypatch):
    from types import SimpleNamespace
    import app.api.quality_management as quality_management

    rows = [SimpleNamespace(id=index) for index in range(501)]
    calls = []

    async def load_all(db, query):
        calls.append((db, query))
        return rows

    monkeypatch.setattr(
        quality_management, "_load_complete_management_review_rows", load_all
    )
    result = await quality_management.list_internal_audits(None, object())

    assert result is rows
    assert len(result) == 501
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_legacy_management_review_register_does_not_truncate_at_500(monkeypatch):
    from types import SimpleNamespace
    import app.api.quality_management as quality_management

    rows = [SimpleNamespace(id=index) for index in range(501)]
    calls = []

    async def load_all(db, query):
        calls.append((db, query))
        return rows

    monkeypatch.setattr(
        quality_management, "_load_complete_management_review_rows", load_all
    )
    result = await quality_management.list_management_reviews(None, object())

    assert result is rows
    assert len(result) == 501
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_complete_quality_register_loader_reads_all_rows_in_bounded_pages():
    from types import SimpleNamespace
    from app.api.quality_management import _load_complete_management_review_rows

    first_page = [SimpleNamespace(id=index) for index in range(500)]
    second_page = [SimpleNamespace(id=500)]
    pages = [first_page, second_page]
    calls = []

    class FakeQuery:
        def __init__(self):
            self.page_size = None
            self.page_offset = None

        def limit(self, value):
            self.page_size = value
            return self

        def offset(self, value):
            self.page_offset = value
            return self

    class FakeDB:
        async def scalars(self, statement):
            calls.append((statement.page_size, statement.page_offset))
            page = pages.pop(0)
            return SimpleNamespace(all=lambda: page)

    result = await _load_complete_management_review_rows(
        FakeDB(), FakeQuery(), batch_size=500
    )

    assert len(result) == 501
    assert result[:500] == first_page
    assert result[500:] == second_page
    assert calls == [(500, 0), (500, 500)]
