import unittest
import pytest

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



def test_nonconformity_closure_requires_uploaded_immutable_effectiveness_evidence():
    from types import SimpleNamespace
    from app.api.quality import _validate_nonconformity_effectiveness_evidence

    with pytest.raises(HTTPException) as exc:
        _validate_nonconformity_effectiveness_evidence([])
    assert exc.value.status_code == 409


def test_nonconformity_effectiveness_evidence_requires_valid_sha256_and_effectiveness_type():
    from types import SimpleNamespace
    from app.api.quality import _validate_nonconformity_effectiveness_evidence

    invalid = SimpleNamespace(
        id=1, evidence_type="effectiveness", sha256="not-a-digest",
        original_filename="verification.pdf", size_bytes=100,
        uploaded_by=7, uploaded_at=None,
    )
    with pytest.raises(HTTPException) as exc:
        _validate_nonconformity_effectiveness_evidence([invalid])
    assert exc.value.status_code == 409

    wrong_type = SimpleNamespace(
        id=2, evidence_type="investigation", sha256="a" * 64,
        original_filename="investigation.pdf", size_bytes=100,
        uploaded_by=7, uploaded_at=None,
    )
    with pytest.raises(HTTPException):
        _validate_nonconformity_effectiveness_evidence([wrong_type])


def test_nonconformity_effectiveness_evidence_returns_immutable_audit_snapshot():
    from types import SimpleNamespace
    from app.api.quality import _validate_nonconformity_effectiveness_evidence

    row = SimpleNamespace(
        id=12, evidence_type="effectiveness", sha256="A" * 64,
        original_filename="retest-result.pdf", size_bytes=2048,
        uploaded_by=19, uploaded_at=None,
    )
    result = _validate_nonconformity_effectiveness_evidence([row])
    assert result == [{
        "evidence_id": 12,
        "filename": "retest-result.pdf",
        "sha256": "a" * 64,
        "size_bytes": 2048,
        "uploaded_by": 19,
        "uploaded_at": None,
    }]


def test_nonconformity_source_links_reject_report_without_matching_task():
    from types import SimpleNamespace
    from app.api.quality import _validate_nonconformity_source_relationships

    report = SimpleNamespace(id=8, task_id=22)
    with pytest.raises(HTTPException) as exc:
        _validate_nonconformity_source_relationships(task=None, report=report, sample_id=None)
    assert exc.value.status_code == 422


def test_nonconformity_source_links_reject_cross_task_report():
    from types import SimpleNamespace
    from app.api.quality import _validate_nonconformity_source_relationships

    task = SimpleNamespace(id=22, sample_id=5)
    report = SimpleNamespace(id=8, task_id=23)
    with pytest.raises(HTTPException) as exc:
        _validate_nonconformity_source_relationships(task=task, report=report, sample_id=5)
    assert exc.value.status_code == 422


def test_nonconformity_source_links_reject_sample_mismatch():
    from types import SimpleNamespace
    from app.api.quality import _validate_nonconformity_source_relationships

    task = SimpleNamespace(id=22, sample_id=5)
    with pytest.raises(HTTPException) as exc:
        _validate_nonconformity_source_relationships(task=task, report=None, sample_id=6)
    assert exc.value.status_code == 422


def test_nonconformity_source_links_accept_consistent_task_report_sample():
    from types import SimpleNamespace
    from app.api.quality import _validate_nonconformity_source_relationships

    task = SimpleNamespace(id=22, sample_id=5)
    report = SimpleNamespace(id=8, task_id=22)
    _validate_nonconformity_source_relationships(task=task, report=report, sample_id=5)


def test_capa_verification_requires_uploaded_implementation_evidence():
    from app.api.quality import _validate_capa_implementation_evidence_links

    with pytest.raises(HTTPException) as exc:
        _validate_capa_implementation_evidence_links([])
    assert exc.value.status_code == 409


def test_capa_implementation_evidence_requires_valid_immutable_digest():
    from app.api.quality import _validate_capa_implementation_evidence_links

    invalid = {
        "link_id": 1, "evidence_id": 9, "link_type": "implementation",
        "sha256": "invalid", "filename": "work-order.pdf",
    }
    with pytest.raises(HTTPException) as exc:
        _validate_capa_implementation_evidence_links([invalid])
    assert exc.value.status_code == 409


def test_capa_implementation_evidence_returns_linked_snapshot():
    from app.api.quality import _validate_capa_implementation_evidence_links

    link = {
        "link_id": 4, "evidence_id": 12, "link_type": "implementation",
        "sha256": "A" * 64, "filename": "corrective-action.pdf",
        "evidence_type": "corrective_action",
    }
    assert _validate_capa_implementation_evidence_links([link]) == [link]


def test_data_correction_audit_snapshot_preserves_before_after_values_and_digests():
    from types import SimpleNamespace
    from app.api.quality import _data_correction_snapshot

    correction = SimpleNamespace(
        id=31, raw_data_id=12,
        previous_values={"ctr": 82.1}, corrected_values={"ctr": 81.7},
        previous_values_sha256="a" * 64, corrected_values_sha256="b" * 64,
        reason="原始录入小数位复核后更正", corrected_by=7, status="approved",
        reviewed_by=9, reviewed_at=None, review_notes="复核原始仪器记录后批准",
        corrected_at=None,
    )
    snapshot = _data_correction_snapshot(correction)
    assert snapshot["id"] == 31
    assert snapshot["raw_data_id"] == 12
    assert snapshot["previous_values"] == {"ctr": 82.1}
    assert snapshot["corrected_values"] == {"ctr": 81.7}
    assert snapshot["previous_values_sha256"] == "a" * 64
    assert snapshot["corrected_values_sha256"] == "b" * 64
    assert snapshot["corrected_by"] == 7
    assert snapshot["reviewed_by"] == 9
    assert snapshot["status"] == "approved"


def test_nonconformity_closure_requires_passed_independent_verification():
    from datetime import datetime, timezone
    from fastapi import HTTPException
    import pytest
    from app.api.quality import _validate_nonconformity_closure_verification

    valid = {
        "actor_id": 40,
        "created_by": 10,
        "owner_id": 20,
        "verified_by": 30,
        "verified_at": datetime(2026, 12, 9, tzinfo=timezone.utc),
        "outcome": "passed",
        "evidence_reference": "EV-NC-2026-0042",
    }
    _validate_nonconformity_closure_verification(**valid)
    for changes in (
        {"outcome": None},
        {"outcome": "failed"},
        {"verified_by": None},
        {"verified_at": None},
        {"evidence_reference": None},
        {"evidence_reference": "   "},
    ):
        with pytest.raises(HTTPException) as exc:
            _validate_nonconformity_closure_verification(**{**valid, **changes})
        assert exc.value.status_code == 409


def test_nc_creator_owner_and_effectiveness_verifier_cannot_close():
    from datetime import datetime, timezone
    from fastapi import HTTPException
    import pytest
    from app.api.quality import _validate_nonconformity_closure_verification

    valid = {
        "actor_id": 40,
        "created_by": 10,
        "owner_id": 20,
        "verified_by": 30,
        "verified_at": datetime(2026, 12, 9, tzinfo=timezone.utc),
        "outcome": "passed",
        "evidence_reference": "EV-NC-2026-0042",
    }
    for actor_id in (10, 20, 30):
        with pytest.raises(HTTPException) as exc:
            _validate_nonconformity_closure_verification(**{**valid, "actor_id": actor_id})
        assert exc.value.status_code == 403
    for verified_by in (10, 20):
        with pytest.raises(HTTPException) as exc:
            _validate_nonconformity_closure_verification(**{**valid, "verified_by": verified_by})
        assert exc.value.status_code == 409


def test_nc_without_owner_can_be_closed_by_independent_reviewer():
    from datetime import datetime, timezone
    from app.api.quality import _validate_nonconformity_closure_verification

    _validate_nonconformity_closure_verification(
        actor_id=40,
        created_by=10,
        owner_id=None,
        verified_by=30,
        verified_at=datetime(2026, 12, 9, tzinfo=timezone.utc),
        outcome="passed",
        evidence_reference="EV-NC-2026-0042",
    )

def test_structured_failure_analysis_gate_requires_acceptance_of_latest_submission():
    from datetime import datetime, timezone, timedelta
    from types import SimpleNamespace
    from app.api.quality import _validate_failure_analysis_acceptance_gate

    first = SimpleNamespace(
        id=101, event_type="structured_failure_analysis_submitted",
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc), details={},
    )
    first_review = SimpleNamespace(
        id=102, event_type="structured_failure_analysis_reviewed",
        created_at=first.created_at + timedelta(minutes=1),
        details={"source_event_id": 101, "decision": "accepted"},
    )
    latest = SimpleNamespace(
        id=103, event_type="structured_failure_analysis_submitted",
        created_at=datetime(2026, 12, 2, tzinfo=timezone.utc), details={},
    )

    # An accepted older analysis must not authorize progression after a newer
    # analysis has been submitted and remains pending review.
    with pytest.raises(HTTPException) as pending:
        _validate_failure_analysis_acceptance_gate([first, first_review, latest])
    assert pending.value.status_code == 409

    latest_review = SimpleNamespace(
        id=104, event_type="structured_failure_analysis_reviewed",
        created_at=latest.created_at + timedelta(minutes=1),
        details={"source_event_id": 103, "decision": "accepted"},
    )
    _validate_failure_analysis_acceptance_gate([first, first_review, latest, latest_review])


def test_structured_failure_analysis_gate_rejects_review_of_wrong_submission_or_decision():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.api.quality import _validate_failure_analysis_acceptance_gate

    submission = SimpleNamespace(
        id=201, event_type="structured_failure_analysis_submitted",
        created_at=datetime(2026, 12, 3, tzinfo=timezone.utc), details={},
    )
    for details in (
        {"source_event_id": 200, "decision": "accepted"},
        {"source_event_id": 201, "decision": "rejected"},
        {"source_event_id": 201, "decision": "needs_more_evidence"},
    ):
        review = SimpleNamespace(
            id=202, event_type="structured_failure_analysis_reviewed",
            created_at=datetime(2026, 12, 3, 0, 1, tzinfo=timezone.utc),
            details=details,
        )
        with pytest.raises(HTTPException) as rejected:
            _validate_failure_analysis_acceptance_gate([submission, review])
        assert rejected.value.status_code == 409


def test_structured_failure_analysis_gate_preserves_legacy_narrative_only_cases():
    from app.api.quality import _validate_failure_analysis_acceptance_gate

    # Existing non-structured NC records remain compatible.
    _validate_failure_analysis_acceptance_gate([])

