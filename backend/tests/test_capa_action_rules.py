"""Independent approval, implementation ownership, and verification rules for CAPA."""
import unittest
import pytest
from datetime import datetime, timezone

from fastapi import HTTPException

from app.api.quality import (
    _check_capa_approval,
    _locked_capa_actions_for_nonconformity_query,
    _check_capa_closure,
    _check_capa_implementation,
    _check_capa_verification,
    _append_nonconformity_event,
    _safe_nc_evidence_name,
    _validate_capa_due_date_extension,
    _check_capa_extension_reviewer,
    _validate_capa_evidence_scope,
    _classify_capa_reminder,
    _capa_verification_audit_details,
)


class CAPAActionWorkflowTests(unittest.TestCase):
    def test_calibration_retest_nonconformity_cannot_close_without_capa(self):
        with self.assertRaises(HTTPException) as error:
            _check_capa_closure([], require_action=True)
        self.assertEqual(error.exception.status_code, 409)
        self.assertIn("require at least one CAPA action", str(error.exception.detail))

    def test_other_nonconformities_keep_existing_optional_capa_behavior(self):
        _check_capa_closure([], require_action=False)

    def test_calibration_retest_nc_requires_verified_capa_before_closure(self):
        with self.assertRaises(HTTPException) as error:
            _check_capa_closure([(101, "implemented", None)], require_action=True)
        self.assertEqual(error.exception.status_code, 409)

        # A fully independently verified corrective action satisfies the CAPA gate.
        _check_capa_closure([(101, "verified", None)], require_action=True)

    def test_calibration_retest_nc_requires_verified_follow_up_for_ineffective_capa(self):
        with self.assertRaises(HTTPException) as error:
            _check_capa_closure(
                [(101, "ineffective", None)], require_action=True,
            )
        self.assertEqual(error.exception.status_code, 409)

        _check_capa_closure(
            [(101, "ineffective", None), (102, "verified", 101)],
            require_action=True,
        )

    def test_capa_verification_audit_captures_implementation_and_independent_review(self):
        from types import SimpleNamespace

        implemented_at = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
        verified_at = datetime(2026, 12, 5, 11, 30, tzinfo=timezone.utc)
        proposed_at = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        approved_at = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)
        due_at = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)
        item = SimpleNamespace(
            id=91, nonconformity_id=42, supersedes_action_id=80,
            action_type="corrective", description="Revalidate chamber temperature uniformity",
            proposed_by=2, proposed_at=proposed_at, owner_id=3, due_at=due_at,
            approved_by=5, approved_at=approved_at, approval_notes="Independently approved",
            implementation_summary="Completed chamber mapping and updated work instruction",
            implemented_by=3, implemented_at=implemented_at,
            implementation_evidence="IMPL-91", status="verified",
            verification_outcome="effective", verification_evidence="VERIFY-91",
            verification_notes="Independent review confirmed no recurrence",
            verified_by=4, verified_at=verified_at,
        )
        details = _capa_verification_audit_details(item, 42)
        self.assertEqual(details["nonconformity_id"], 42)
        self.assertEqual(details["implementation_evidence"], "IMPL-91")
        self.assertEqual(details["verification_evidence"], "VERIFY-91")
        self.assertEqual(details["proposed_by"], 2)
        self.assertEqual(details["owner_id"], 3)
        self.assertEqual(details["implemented_by"], 3)
        self.assertEqual(details["verified_by"], 4)
        self.assertEqual(details["implemented_at"], implemented_at.isoformat())
        self.assertEqual(details["verified_at"], verified_at.isoformat())
        self.assertEqual(details["supersedes_action_id"], 80)
        self.assertEqual(details["description"], "Revalidate chamber temperature uniformity")
        self.assertEqual(details["due_at"], due_at.isoformat())
        self.assertEqual(details["proposed_at"], proposed_at.isoformat())
        self.assertEqual(details["approved_by"], 5)
        self.assertEqual(details["approved_at"], approved_at.isoformat())
        self.assertEqual(details["approval_notes"], "Independently approved")
        self.assertEqual(details["implementation_summary"], "Completed chamber mapping and updated work instruction")

    def test_capa_reminder_timing_windows(self):
        now = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
        self.assertEqual(_classify_capa_reminder(due_at=datetime(2026, 11, 30, tzinfo=timezone.utc), now=now), "overdue")
        self.assertEqual(_classify_capa_reminder(due_at=datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc), now=now), "overdue_escalated")
        self.assertEqual(_classify_capa_reminder(due_at=datetime(2026, 12, 1, 23, 59, tzinfo=timezone.utc), now=now), "due_today")
        self.assertEqual(_classify_capa_reminder(due_at=datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc), now=now), "due_soon")
        self.assertIsNone(_classify_capa_reminder(due_at=datetime(2026, 12, 5, 9, 1, tzinfo=timezone.utc), now=now))

    def test_nonconformity_cannot_close_with_unverified_capa(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_closure([(1, "verified", None), (2, "implemented", None)])
        self.assertEqual(ctx.exception.status_code, 409)

    def test_nonconformity_can_close_when_all_capa_actions_verified(self):
        _check_capa_closure([(1, "verified", None), (2, "verified", None)])

    def test_ineffective_action_needs_verified_follow_up_before_closure(self):
        _check_capa_closure([(10, "ineffective", None), (11, "verified", 10)])

    def test_ineffective_action_without_follow_up_blocks_closure(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_closure([(10, "ineffective", None)])
        self.assertEqual(ctx.exception.status_code, 409)

    def test_capa_follow_up_link_must_reference_action_in_same_nonconformity(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_closure([(11, "verified", 999)])
        self.assertEqual(ctx.exception.status_code, 409)

    def test_capa_follow_up_link_must_reference_ineffective_predecessor(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_closure([
                (10, "verified", None),
                (11, "verified", 10),
            ])
        self.assertEqual(ctx.exception.status_code, 409)

    def test_ineffective_follow_up_chain_can_close_when_final_replacement_is_verified(self):
        _check_capa_closure([
            (10, "ineffective", None),
            (11, "ineffective", 10),
            (12, "ineffective", 11),
            (13, "verified", 12),
        ])

    def test_ineffective_follow_up_chain_with_unresolved_terminal_action_blocks_closure(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_closure([
                (10, "ineffective", None),
                (11, "ineffective", 10),
                (12, "implemented", 11),
            ])
        self.assertEqual(ctx.exception.status_code, 409)

    def test_all_independent_ineffective_branches_need_verified_resolution(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_closure([
                (10, "ineffective", None),
                (11, "verified", 10),
                (20, "ineffective", None),
            ])
        self.assertEqual(ctx.exception.status_code, 409)

    def test_legacy_nonconformity_without_capa_actions_remains_eligible(self):
        _check_capa_closure([])

    def test_proposer_cannot_approve(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_approval(status_value="proposed", proposed_by=1, owner_id=2, actor_id=1)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_action_owner_cannot_approve(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_approval(status_value="proposed", proposed_by=1, owner_id=2, actor_id=2)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_independent_reviewer_can_approve_proposal(self):
        _check_capa_approval(status_value="proposed", proposed_by=1, owner_id=2, actor_id=3)

    def test_unapproved_action_cannot_be_implemented(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_implementation(status_value="proposed", owner_id=2, actor_id=2)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_only_assigned_owner_can_implement(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_implementation(status_value="approved", owner_id=2, actor_id=3)
        self.assertEqual(ctx.exception.status_code, 403)
        _check_capa_implementation(status_value="approved", owner_id=2, actor_id=2)

    def test_proposer_cannot_verify_own_action(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_verification(status_value="implemented", proposed_by=1, owner_id=2, implemented_by=2, actor_id=1)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_owner_and_implementer_cannot_verify(self):
        for actor_id in (2, 4):
            with self.assertRaises(HTTPException) as ctx:
                _check_capa_verification(status_value="implemented", proposed_by=1, owner_id=2, implemented_by=4, actor_id=actor_id)
            self.assertEqual(ctx.exception.status_code, 403)

    def test_independent_person_can_verify_implemented_action(self):
        _check_capa_verification(status_value="implemented", proposed_by=1, owner_id=2, implemented_by=4, actor_id=5)

    def test_unimplemented_action_cannot_be_verified(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_capa_verification(status_value="approved", proposed_by=1, owner_id=2, implemented_by=2, actor_id=5)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_evidence_filename_is_sanitized_and_bounded(self):
        self.assertEqual(_safe_nc_evidence_name('folder\\\\result.pdf'), 'result.pdf')
        with self.assertRaises(HTTPException):
            _safe_nc_evidence_name('..')


    def test_capa_extension_requires_active_action_and_later_future_date(self):
        from datetime import datetime, timezone, timedelta
        now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        current = now + timedelta(days=2)
        requested = now + timedelta(days=5)
        normalized = _validate_capa_due_date_extension(
            status_value="approved", current_due_at=current,
            requested_due_at=requested, now=now,
        )
        self.assertEqual(normalized, (current, requested))
        with self.assertRaises(HTTPException) as ctx:
            _validate_capa_due_date_extension(
                status_value="proposed", current_due_at=current,
                requested_due_at=requested, now=now,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            _validate_capa_due_date_extension(
                status_value="approved", current_due_at=current,
                requested_due_at=current, now=now,
            )
        self.assertEqual(ctx.exception.status_code, 422)

    def test_capa_extension_rejects_timezone_naive_request(self):
        from datetime import datetime, timezone, timedelta
        now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
        with self.assertRaises(HTTPException) as ctx:
            _validate_capa_due_date_extension(
                status_value="implemented", current_due_at=now + timedelta(days=1),
                requested_due_at=datetime(2026, 12, 10), now=now,
            )
        self.assertEqual(ctx.exception.status_code, 422)


    def test_capa_extension_reviewer_must_be_independent(self):
        _check_capa_extension_reviewer(requested_by=1, action_owner_id=2, action_proposed_by=3, actor_id=4)
        for actor_id in (1, 2, 3):
            with self.assertRaises(HTTPException) as ctx:
                _check_capa_extension_reviewer(
                    requested_by=1, action_owner_id=2,
                    action_proposed_by=3, actor_id=actor_id,
                )
            self.assertEqual(ctx.exception.status_code, 403)

    def test_capa_evidence_must_belong_to_same_nonconformity(self):
        _validate_capa_evidence_scope(action_nonconformity_id=12, evidence_nonconformity_id=12)
        with self.assertRaises(HTTPException) as ctx:
            _validate_capa_evidence_scope(action_nonconformity_id=12, evidence_nonconformity_id=99)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_nonconformity_timeline_event_is_append_only_record_with_actor_and_details(self):
        class Collector:
            def __init__(self):
                self.items = []
            def add(self, item):
                self.items.append(item)

        db = Collector()
        _append_nonconformity_event(
            db,
            nonconformity_id=42,
            event_type="capa_action_verified",
            actor_id=7,
            details={"action_id": 9, "outcome": "effective", "evidence_reference": "EV-2026-009"},
        )
        self.assertEqual(len(db.items), 1)
        event = db.items[0]
        self.assertEqual(event.nonconformity_id, 42)
        self.assertEqual(event.event_type, "capa_action_verified")
        self.assertEqual(event.actor_id, 7)
        self.assertEqual(event.details["evidence_reference"], "EV-2026-009")


if __name__ == "__main__":
    unittest.main()



def test_capa_escalation_review_payload_requires_assessment_and_action_plan():
    from pydantic import ValidationError
    from app.schemas_quality import CAPAEscalationReviewCreate

    try:
        CAPAEscalationReviewCreate(risk_level="high", assessment="short", action_plan="short")
    except ValidationError:
        pass
    else:
        raise AssertionError("short escalation assessment and action plan must be rejected")

    payload = CAPAEscalationReviewCreate(
        risk_level="high",
        assessment="影响客户样品检测结果，需要立即评估在测批次和已交付报告",
        action_plan="暂停相关样品后续处理并完成复核，形成独立证据记录",
    )
    assert payload.risk_level == "high"


def test_capa_closure_query_locks_complete_action_state_and_follow_up_links():
    from sqlalchemy.dialects import postgresql

    sql = str(_locked_capa_actions_for_nonconformity_query(42).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "for update" in sql
    assert "capa_actions.nonconformity_id" in sql
    assert "capa_actions.status" in sql
    assert "capa_actions.supersedes_action_id" in sql
    assert "order by capa_actions.id" in sql



def test_capa_verification_requires_non_whitespace_evidence_and_notes():
    from pydantic import ValidationError
    from app.schemas_quality import CAPAActionVerification

    CAPAActionVerification(
        outcome="effective",
        evidence_reference="EV-2026-009",
        notes="Reviewed the follow-up sample results and confirmed the action is effective.",
    )
    for evidence, notes in (
        ("   ", "Reviewed the follow-up sample results and confirmed the action is effective."),
        ("EV-2026-009", "          "),
    ):
        try:
            CAPAActionVerification(
                outcome="effective",
                evidence_reference=evidence,
                notes=notes,
            )
        except ValidationError:
            pass
        else:
            raise AssertionError("whitespace-only CAPA verification data must be rejected")


def test_capa_action_creation_requires_timezone_aware_due_date():
    from datetime import timedelta
    from pydantic import ValidationError
    from app.schemas_quality import CAPAActionCreate

    CAPAActionCreate(
        action_type="corrective",
        description="Revalidate the affected test method and review all impacted results.",
        owner_id=12,
        due_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
    )
    with pytest.raises(ValidationError):
        CAPAActionCreate(
            action_type="corrective",
            description="Revalidate the affected test method and review all impacted results.",
            owner_id=12,
            due_at=datetime(2026, 12, 31),
        )


def test_capa_action_due_date_must_be_future_and_aware():
    from datetime import timedelta
    from app.api.quality import _validate_capa_action_due_at

    now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    assert _validate_capa_action_due_at(now + timedelta(seconds=1), now=now) == now + timedelta(seconds=1)
    for due_at in (now, now - timedelta(seconds=1), now.replace(tzinfo=None)):
        with pytest.raises(HTTPException) as exc:
            _validate_capa_action_due_at(due_at, now=now)
        assert exc.value.status_code == 422


def test_capa_action_owner_must_remain_active_at_review_and_implementation():
    import asyncio
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api.quality import _validate_capa_action_owner_active

    class FakeDB:
        def __init__(self, users):
            self.users = users

        async def get(self, model, user_id, **kwargs):
            return self.users.get(user_id)

    asyncio.run(_validate_capa_action_owner_active(
        FakeDB({71: SimpleNamespace(is_active=True)}), 71
    ))
    for users in ({71: SimpleNamespace(is_active=False)}, {}):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(_validate_capa_action_owner_active(FakeDB(users), 71))
        assert exc.value.status_code == 409



def test_capa_due_date_extension_payload_requires_timezone_aware_datetime():
    from datetime import datetime, timezone
    from pydantic import ValidationError
    from app.schemas_quality import CAPADueDateExtensionCreate

    CAPADueDateExtensionCreate(
        requested_due_at=datetime(2027, 1, 15, tzinfo=timezone.utc),
        reason="Additional validation work is required after the method impact review.",
        evidence_reference="EV-CAPA-EXT-01",
    )
    with pytest.raises(ValidationError):
        CAPADueDateExtensionCreate(
            requested_due_at=datetime(2027, 1, 15),
            reason="Additional validation work is required after the method impact review.",
            evidence_reference="EV-CAPA-EXT-01",
        )


def test_capa_due_date_extension_helper_rejects_naive_datetime():
    from datetime import datetime, timezone
    from app.api.quality import _validate_capa_due_date_extension

    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    with pytest.raises(HTTPException) as exc:
        _validate_capa_due_date_extension(
            status_value="approved",
            current_due_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            requested_due_at=datetime(2027, 1, 1),
            now=now,
        )
    assert exc.value.status_code == 422



def test_capa_escalation_target_resolution_requires_timezone_aware_future_date():
    from datetime import datetime, timedelta, timezone
    from pydantic import ValidationError
    from app.schemas_quality import CAPAEscalationReviewCreate
    from app.api.quality import _validate_capa_escalation_target_resolution_at

    now = datetime(2026, 12, 9, tzinfo=timezone.utc)
    CAPAEscalationReviewCreate(
        risk_level="high",
        assessment="The overdue corrective action may affect previously released results.",
        action_plan="Complete impact review and retain the decision evidence.",
        target_resolution_at=now + timedelta(days=2),
    )
    with pytest.raises(ValidationError):
        CAPAEscalationReviewCreate(
            risk_level="high",
            assessment="The overdue corrective action may affect previously released results.",
            action_plan="Complete impact review and retain the decision evidence.",
            target_resolution_at=now.replace(tzinfo=None),
        )
    _validate_capa_escalation_target_resolution_at(now + timedelta(days=2), now=now)
    for target in (now, now - timedelta(seconds=1), now.replace(tzinfo=None)):
        with pytest.raises(HTTPException) as exc:
            _validate_capa_escalation_target_resolution_at(target, now=now)
        assert exc.value.status_code == 422


def test_capa_extension_orm_review_requires_independent_reviewer_and_timezone():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.quality import CAPADueDateExtension, _block_capa_extension_mutation

    def reviewed_extension(*, reviewer_id, reviewed_at):
        item = CAPADueDateExtension(
            id=41, action_id=9,
            previous_due_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            requested_due_at=datetime(2026, 12, 30, tzinfo=timezone.utc),
            reason="Additional validation required",
            evidence_reference="EV-EXT-41", status="pending",
            requested_by=10, reviewed_by=None, reviewed_at=None,
            review_notes=None,
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        item.status = "approved"
        item.reviewed_by = reviewer_id
        item.reviewed_at = reviewed_at
        item.review_notes = "Independent extension review completed"
        return item

    _block_capa_extension_mutation(
        None, None,
        reviewed_extension(
            reviewer_id=11,
            reviewed_at=datetime(2026, 12, 10, 10, tzinfo=timezone.utc),
        ),
    )
    for reviewer_id, reviewed_at in (
        (10, datetime(2026, 12, 10, 10, tzinfo=timezone.utc)),
        (True, datetime(2026, 12, 10, 10, tzinfo=timezone.utc)),
        (11, datetime(2026, 12, 10, 10)),
    ):
        with pytest.raises(ValueError, match="independent review"):
            _block_capa_extension_mutation(
                None, None,
                reviewed_extension(reviewer_id=reviewer_id, reviewed_at=reviewed_at),
            )


class CAPAActionModelLifecycleGuardTests(unittest.TestCase):
    def _item(self, status="proposed"):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.quality import CAPAAction

        item = CAPAAction(
            id=990, nonconformity_id=12, supersedes_action_id=None,
            action_type="corrective", description="Correct the identified test process deviation",
            owner_id=30, due_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
            status=status, proposed_by=20,
            proposed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            approved_by=None, approved_at=None, approval_notes=None,
            implementation_summary=None, implementation_evidence=None,
            implemented_by=None, implemented_at=None,
            verification_outcome=None, verification_evidence=None,
            verification_notes=None, verified_by=None, verified_at=None,
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        return item

    def test_capa_model_requires_independent_approval_and_aware_time(self):
        from app.models.quality import _guard_capa_action_update

        item = self._item()
        item.status = "approved"
        item.approved_by = 21
        item.approved_at = datetime.now(timezone.utc)
        item.approval_notes = "Independently reviewed the proposed corrective action"
        _guard_capa_action_update(None, None, item)

        for reviewer in (20, 30, True, 0, -1):
            invalid = self._item()
            invalid.status = "approved"
            invalid.approved_by = reviewer
            invalid.approved_at = datetime.now(timezone.utc)
            invalid.approval_notes = "Independently reviewed the proposed corrective action"
            with self.assertRaisesRegex(ValueError, "provenance-validated"):
                _guard_capa_action_update(None, None, invalid)

        naive = self._item()
        naive.status = "approved"
        naive.approved_by = 21
        naive.approved_at = datetime(2026, 12, 10, 10, 0)
        naive.approval_notes = "Independently reviewed the proposed corrective action"
        with self.assertRaisesRegex(ValueError, "provenance-validated"):
            _guard_capa_action_update(None, None, naive)

    def test_capa_model_enforces_owner_implementation_and_independent_verification(self):
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.quality import _guard_capa_action_update

        implementation = self._item("approved")
        implementation.status = "implemented"
        implementation.implementation_summary = "Completed the corrective action and retrained staff"
        implementation.implementation_evidence = "TRAINING-990"
        implementation.implemented_by = 30
        implementation.implemented_at = datetime.now(timezone.utc)
        _guard_capa_action_update(None, None, implementation)

        wrong_owner = self._item("approved")
        wrong_owner.status = "implemented"
        wrong_owner.implementation_summary = "Completed the corrective action and retrained staff"
        wrong_owner.implementation_evidence = "TRAINING-990"
        wrong_owner.implemented_by = 31
        wrong_owner.implemented_at = datetime.now(timezone.utc)
        with self.assertRaisesRegex(ValueError, "provenance-validated"):
            _guard_capa_action_update(None, None, wrong_owner)

        verification = self._item("implemented")
        set_committed_value(verification, "implemented_by", 30)
        verification.status = "verified"
        verification.verification_outcome = "effective"
        verification.verification_evidence = "EFFECTIVENESS-990"
        verification.verification_notes = "No recurrence observed during the defined monitoring period"
        verification.verified_by = 22
        verification.verified_at = datetime.now(timezone.utc)
        _guard_capa_action_update(None, None, verification)

        same_implementer = self._item("implemented")
        set_committed_value(same_implementer, "implemented_by", 30)
        same_implementer.status = "verified"
        same_implementer.verification_outcome = "effective"
        same_implementer.verification_evidence = "EFFECTIVENESS-990"
        same_implementer.verification_notes = "No recurrence observed during the defined monitoring period"
        same_implementer.verified_by = 30
        same_implementer.verified_at = datetime.now(timezone.utc)
        with self.assertRaisesRegex(ValueError, "provenance-validated"):
            _guard_capa_action_update(None, None, same_implementer)

    def test_capa_model_insert_requires_open_nc_and_proposed_only_state(self):
        from app.models.quality import CAPAAction, _validate_capa_action_insert

        class Result:
            def __init__(self, row):
                self.row = row
            def mappings(self):
                return self
            def first(self):
                return self.row

        class Connection:
            def __init__(self, nc_row, previous_row=None):
                self.nc_row = nc_row
                self.previous_row = previous_row
                self.statements = []
            def execute(self, statement, params):
                sql = str(statement).lower()
                self.statements.append(sql)
                if "from nonconformities" in sql:
                    return Result(self.nc_row)
                return Result(self.previous_row)

        def item(**changes):
            values = dict(
                nonconformity_id=12, supersedes_action_id=None,
                action_type="corrective",
                description="Correct the identified test process deviation",
                owner_id=30, due_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
                status="proposed", proposed_by=20,
                proposed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
                approved_by=None, approved_at=None, approval_notes=None,
                implementation_summary=None, implementation_evidence=None,
                implemented_by=None, implemented_at=None,
                verification_outcome=None, verification_evidence=None,
                verification_notes=None, verified_by=None, verified_at=None,
            )
            values.update(changes)
            return CAPAAction(**values)

        open_nc = {"status": "action_pending"}
        connection = Connection(open_nc)
        _validate_capa_action_insert(None, connection, item())
        self.assertIn("for update", connection.statements[0])
        defaulted = item(proposed_at=None, status=None)
        _validate_capa_action_insert(None, Connection(open_nc), defaulted)
        self.assertEqual(defaulted.status, "proposed")
        self.assertIsNotNone(defaulted.proposed_at.tzinfo)

        invalid = (
            (open_nc, item(status="verified"), None),
            (open_nc, item(owner_id=20), None),
            (open_nc, item(due_at=datetime(2026, 12, 20)), None),
            (open_nc, item(verified_by=44), None),
            ({"status": "closed"}, item(), None),
            (open_nc, item(supersedes_action_id=88), None),
            (open_nc, item(supersedes_action_id=88), {
                "nonconformity_id": 99, "status": "ineffective",
            }),
            (open_nc, item(supersedes_action_id=88), {
                "nonconformity_id": 12, "status": "approved",
            }),
        )
        for nc_row, candidate, previous in invalid:
            with self.subTest(status=candidate.status, supersedes=candidate.supersedes_action_id):
                with self.assertRaises(ValueError):
                    _validate_capa_action_insert(
                        None, Connection(nc_row, previous), candidate,
                    )

    def test_capa_model_blocks_skipped_transitions_and_deletion(self):
        from app.models.quality import _guard_capa_action_update, _block_capa_action_delete

        skipped = self._item("proposed")
        skipped.status = "implemented"
        with self.assertRaisesRegex(ValueError, "provenance-validated"):
            _guard_capa_action_update(None, None, skipped)

        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_capa_action_delete(None, None, self._item())



def test_capa_database_guard_enforces_lifecycle_evidence_and_extension_history():
    from pathlib import Path

    migration = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0232_capa_lifecycle_database_guard.py"
    source = migration.read_text(encoding="utf-8")
    for required in (
        "trg_capa_action_lifecycle_guard",
        "trg_capa_evidence_link_guard",
        "trg_nonconformity_event_append_only",
        "trg_capa_extension_lifecycle_guard",
        "trg_capa_action_timeline_event_required",
        "trg_capa_evidence_timeline_event_required",
        "trg_capa_extension_timeline_event_required",
        "DEFERRABLE INITIALLY DEFERRED",
        "CAPA due date change requires its approved extension record",
        "CAPA verification requires its immutable verification event",
        "CAPA verification requires an independent verifier",
        "AND l.link_type = 'effectiveness'",
        "AND e.evidence_type = 'effectiveness'",
        "trg_capa_extension_timeline_event_required",
        "l.link_type = 'effectiveness'",
        "e.evidence_type = 'effectiveness'",
        "CAPA evidence link requires its immutable nonconformity timeline event",
        "uq_capa_due_date_extension_one_pending",
        "Duplicate pending CAPA due-date extension requests must be reconciled",
    ):
        assert required in source



def test_capa_api_timeline_payloads_match_deferred_database_guards():
    """Keep API event details aligned with the PostgreSQL deferred provenance checks."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    api = (root / "app" / "api" / "quality.py").read_text(encoding="utf-8")
    migration = (root / "migrations" / "versions" / "0232_capa_lifecycle_database_guard.py").read_text(encoding="utf-8")

    contracts = (
        (
            "async def create_capa_action",
            'event_type="capa_action_proposed"',
            '"action_type": item.action_type',
            '"description": item.description',
            '"owner_id": item.owner_id',
            '"due_at": item.due_at.isoformat()',
            "e.details->>'action_type' = NEW.action_type",
            "e.details->>'description' = NEW.description",
            "(e.details->>'owner_id')::integer = NEW.owner_id",
            "(e.details->>'due_at')::timestamptz = NEW.due_at",
        ),
        (
            "async def review_capa_action",
            'event_type="capa_action_reviewed"',
            '"decision": payload.decision',
            '"notes": payload.notes',
            "e.details->>'decision' = NEW.status",
            "e.details->>'notes' = NEW.approval_notes",
        ),
        (
            "async def implement_capa_action",
            'event_type="capa_action_implemented"',
            '"summary": payload.summary',
            '"evidence_reference": payload.evidence_reference',
            "e.details->>'summary' = NEW.implementation_summary",
            "e.details->>'evidence_reference' = NEW.implementation_evidence",
        ),
        (
            "async def verify_capa_action",
            'event_type="capa_action_verified"',
            '"outcome": payload.outcome',
            '"evidence_reference": payload.evidence_reference',
            '"notes": payload.notes',
            "e.details->>'outcome' = NEW.verification_outcome",
            "e.details->>'evidence_reference' = NEW.verification_evidence",
            "e.details->>'notes' = NEW.verification_notes",
        ),
        (
            "async def link_capa_evidence",
            'event_type="capa_evidence_linked"',
            '"filename": evidence.original_filename',
            '"sha256": evidence.sha256',
            '"link_type": payload.link_type',
            '"note": payload.note',
            "e.details->>'filename' = n.original_filename",
            "e.details->>'sha256' = n.sha256",
            "e.details->>'link_type' = NEW.link_type",
            "e.details->>'note' IS NOT DISTINCT FROM NEW.note",
        ),
        (
            "async def request_capa_due_date_extension",
            'event_type="capa_due_date_extension_requested"',
            '"extension_id": extension.id',
            '"previous_due_at": current_due.isoformat()',
            '"requested_due_at": requested_due.isoformat()',
            "e.details->>'reason' = NEW.reason",
            "e.details->>'evidence_reference' = NEW.evidence_reference",
        ),
        (
            "async def review_capa_due_date_extension",
            'event_type="capa_due_date_extension_reviewed"',
            '"decision": payload.decision',
            '"effective_due_at": extension.requested_due_at.isoformat() if payload.decision == "approved" else current_due.isoformat()',
            '"notes": payload.notes',
            "e.details->>'decision' = NEW.status",
            "e.details->>'notes' = NEW.review_notes",
        ),
    )

    for contract in contracts:
        endpoint, *tokens = contract
        start = api.index(endpoint)
        next_endpoint = api.find("\\n@router.", start + len(endpoint))
        body = api[start:next_endpoint if next_endpoint >= 0 else len(api)]
        for token in tokens[:len(tokens) // 2]:
            assert token in body, f"{endpoint} is missing event payload field: {token}"
        for token in tokens[len(tokens) // 2:]:
            assert token in migration, f"Database provenance guard is missing: {token}"
