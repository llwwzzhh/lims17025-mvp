import pytest
from pydantic import ValidationError
from app.schemas_method_change_impact import MethodChangeImpactCreate,MethodChangeImpactReview

def test_method_change_requires_distinct_versions_and_impact_evidence():
    payload=MethodChangeImpactCreate(change_code="MCH-OPTO-001",method_document_id=1,from_version="1.0",to_version="2.0",change_summary="Revision changes test conditions and measurement procedure.",technical_change_details={"changed_parameters":["temperature"],"changed_steps":["measurement sequence"]},impact_evaluation="Assess impact on optocoupler product family, test stage, measurement characteristics, existing records, active tasks and issued reports.",evidence_references=["revision-diff.pdf","technical-review.xlsx"])
    assert payload.from_version=="1.0"
    with pytest.raises(ValidationError):
        MethodChangeImpactCreate(**{**payload.model_dump(),"to_version":"1.0"})
    with pytest.raises(ValidationError):
        MethodChangeImpactCreate(**{**payload.model_dump(),"evidence_references":[" ",""]})

def test_method_change_review_requires_valid_disposition_and_conclusion():
    MethodChangeImpactReview(disposition="revalidation_required",review_conclusion="The revised method changes test conditions and requires independent revalidation before use.")
    with pytest.raises(ValidationError):
        MethodChangeImpactReview(disposition="accept",review_conclusion="The revised method changes test conditions and requires independent revalidation before use.")
    with pytest.raises(ValidationError):
        MethodChangeImpactReview(disposition="no_impact",review_conclusion="ok")

from app.models.method_change_impact import MethodChangeImpactEvent, _block_method_change_event_update, _block_method_change_event_delete


def test_method_change_impact_event_is_append_only():
    event = MethodChangeImpactEvent()
    with pytest.raises(ValueError, match="append-only"):
        _block_method_change_event_update(None, None, event)
    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_method_change_event_delete(None, None, event)


def test_method_change_impact_locks_all_historical_task_and_report_sources():
    from sqlalchemy.dialects import postgresql
    from app.api.method_change_impacts import (
        _locked_method_change_templates_query,
        _locked_method_change_tasks_query,
        _locked_method_change_reports_query,
    )

    statements = [
        (_locked_method_change_templates_query(7, "1.0"), "test_templates"),
        (_locked_method_change_tasks_query([3, 4]), "test_tasks"),
        (_locked_method_change_reports_query([8, 9]), "reports"),
    ]
    for statement, table_name in statements:
        compiled = str(statement.compile(dialect=postgresql.dialect())).lower()
        assert "for update" in compiled
        assert table_name in compiled
    task_sql = str(_locked_method_change_tasks_query([3, 4]).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "where test_tasks.status" not in task_sql


def test_method_change_assessment_change_code_is_database_unique():
    from app.models.method_change_impact import MethodChangeImpactAssessment

    assert MethodChangeImpactAssessment.__table__.c.change_code.unique is True


def test_method_change_create_rejects_whitespace_only_required_fields():
    valid = dict(
        change_code="MCH-OPTO-002", method_document_id=1, from_version="1.0",
        to_version="2.0",
        change_summary="Revision changes test conditions and measurement procedure.",
        technical_change_details={"changed_parameters": ["temperature"]},
        impact_evaluation="Assess impact on optocoupler products, test methods, records and issued reports.",
        evidence_references=["revision-diff.pdf"],
    )
    for field in ("change_code", "from_version", "to_version", "change_summary", "impact_evaluation"):
        with pytest.raises(ValidationError):
            MethodChangeImpactCreate(**{**valid, field: "   "})
    with pytest.raises(ValidationError):
        MethodChangeImpactCreate(**{**valid, "evidence_references": ["   "]})


def test_method_change_impact_review_rejects_changed_affected_snapshot():
    from fastapi import HTTPException
    from app.api.method_change_impacts import _validate_method_change_impact_snapshot

    _validate_method_change_impact_snapshot(
        recorded_template_ids=[1, 2], current_template_ids=[2, 1],
        recorded_task_ids=[3], current_task_ids=[3],
        recorded_report_ids=[4], current_report_ids=[4],
    )
    cases = [
        {"recorded_template_ids": [1], "current_template_ids": [1, 2],
         "recorded_task_ids": [3], "current_task_ids": [3],
         "recorded_report_ids": [4], "current_report_ids": [4]},
        {"recorded_template_ids": [1], "current_template_ids": [1],
         "recorded_task_ids": [3], "current_task_ids": [3, 5],
         "recorded_report_ids": [4], "current_report_ids": [4]},
        {"recorded_template_ids": [1], "current_template_ids": [1],
         "recorded_task_ids": [3], "current_task_ids": [3],
         "recorded_report_ids": [4], "current_report_ids": [4, 6]},
    ]
    for case in cases:
        with pytest.raises(HTTPException) as exc:
            _validate_method_change_impact_snapshot(**case)
        assert exc.value.status_code == 409


def test_method_change_transition_is_database_unique():
    from app.models.method_change_impact import MethodChangeImpactAssessment

    constraints = {
        constraint.name: tuple(column.name for column in constraint.columns)
        for constraint in MethodChangeImpactAssessment.__table__.constraints
        if constraint.name
    }
    assert constraints["uq_method_change_impact_transition"] == (
        "method_document_id", "from_version", "to_version"
    )


def test_in_progress_task_cannot_complete_after_method_change_without_no_impact_approval():
    from fastapi import HTTPException
    from app.api.core import _validate_in_progress_task_method_transition

    _validate_in_progress_task_method_transition(
        task_method_version="2.0", current_method_version="2.0",
        assessment_status=None, disposition=None,
    )
    _validate_in_progress_task_method_transition(
        task_method_version="1.0", current_method_version="2.0",
        assessment_status="approved", disposition="no_impact",
    )
    for status, disposition in (
        (None, None), ("pending", None), ("approved", "retest_required"),
        ("approved", "revalidation_required"), ("approved", "withdraw_method"),
        ("rejected", None),
    ):
        with pytest.raises(HTTPException) as exc:
            _validate_in_progress_task_method_transition(
                task_method_version="1.0", current_method_version="2.0",
                assessment_status=status, disposition=disposition,
            )
        assert exc.value.status_code == 409



def test_method_change_audit_snapshot_preserves_exact_affected_records_and_evidence():
    from types import SimpleNamespace
    from app.api.method_change_impacts import _method_change_impact_audit_snapshot

    item = SimpleNamespace(
        id=19, change_code="MCH-OPTO-019", method_document_id=7,
        from_version="1.0", to_version="2.0",
        affected_template_ids=[2, 4], affected_task_ids=[11, 12],
        affected_report_ids=[21], impact_evaluation="Assess measurement impact",
        evidence_references=["revision-diff.pdf", "validation-plan.xlsx"],
    )
    assert _method_change_impact_audit_snapshot(item) == {
        "assessment_id": 19,
        "change_code": "MCH-OPTO-019",
        "method_document_id": 7,
        "from_version": "1.0",
        "to_version": "2.0",
        "affected_template_ids": [2, 4],
        "affected_task_ids": [11, 12],
        "affected_report_ids": [21],
        "impact_evaluation": "Assess measurement impact",
        "evidence_references": ["revision-diff.pdf", "validation-plan.xlsx"],
    }


def test_method_change_application_requires_approved_supported_disposition():
    from fastapi import HTTPException
    from app.api.method_change_impacts import _validate_method_change_application

    for status, disposition in (
        ("pending", "no_impact"),
        ("rejected", "no_impact"),
        ("approved", None),
        ("approved", "unknown"),
    ):
        with pytest.raises(HTTPException) as exc:
            _validate_method_change_application(
                assessment_status=status, disposition=disposition,
            )
        assert exc.value.status_code == 409

    for disposition in (
        "no_impact", "revalidation_required", "retest_required", "withdraw_method",
    ):
        _validate_method_change_application(
            assessment_status="approved", disposition=disposition,
        )


def test_method_change_application_event_is_append_only():
    from app.models.method_change_impact import MethodChangeImpactEvent

    event = MethodChangeImpactEvent(
        assessment_id=1, event_type="impact_assessment_applied",
        details={"disposition": "no_impact"}, actor_id=2,
    )
    with pytest.raises(ValueError, match="append-only"):
        _block_method_change_event_update(None, None, event)
    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_method_change_event_delete(None, None, event)


def test_new_template_must_pin_approved_current_controlled_method_revision():
    from fastapi import HTTPException
    from app.api.core import _validate_template_method_revision_for_creation

    _validate_template_method_revision_for_creation(
        document_status="active", current_version="2.0",
        requested_version="2.0", document_version_status="approved",
    )
    cases = [
        {"document_status": "draft", "current_version": "2.0",
         "requested_version": "2.0", "document_version_status": "approved"},
        {"document_status": "active", "current_version": "2.0",
         "requested_version": "1.0", "document_version_status": "approved"},
        {"document_status": "active", "current_version": "2.0",
         "requested_version": None, "document_version_status": "approved"},
        {"document_status": "active", "current_version": "2.0",
         "requested_version": "2.0", "document_version_status": "pending"},
    ]
    for case in cases:
        with pytest.raises(HTTPException) as exc:
            _validate_template_method_revision_for_creation(**case)
        assert exc.value.status_code == 409


def test_method_change_impact_assessment_allows_only_one_complete_independent_review():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.method_change_impact import (
        MethodChangeImpactAssessment, _guard_method_change_assessment_update,
    )

    item = MethodChangeImpactAssessment(
        id=31, change_code="MCH-GUARD-031", method_document_id=7,
        from_version="1.0", to_version="2.0",
        change_summary="Controlled procedure revision.",
        technical_change_details={"changed_steps": ["measurement"]},
        impact_evaluation="Evaluate effect on methods, records and reports.",
        evidence_references=["diff.pdf"], affected_template_ids=[1],
        affected_task_ids=[2], affected_report_ids=[3],
        status="pending", created_by=10,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.proposed_disposition = "revalidation_required"
    item.review_conclusion = "Independent review confirms revalidation is required before use."
    item.status = "approved"
    item.reviewed_by = 11
    item.reviewed_at = datetime(2026, 12, 9, tzinfo=timezone.utc)
    _guard_method_change_assessment_update(None, None, item)


def test_method_change_impact_approved_review_and_snapshot_cannot_be_modified_or_deleted():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.method_change_impact import (
        MethodChangeImpactAssessment,
        _guard_method_change_assessment_update,
        _block_method_change_assessment_delete,
    )

    item = MethodChangeImpactAssessment(
        id=32, change_code="MCH-GUARD-032", method_document_id=7,
        from_version="1.0", to_version="2.0",
        change_summary="Controlled procedure revision.",
        technical_change_details={"changed_steps": ["measurement"]},
        impact_evaluation="Evaluate effect on methods, records and reports.",
        evidence_references=["diff.pdf"], affected_template_ids=[1],
        affected_task_ids=[2], affected_report_ids=[3],
        proposed_disposition="no_impact",
        review_conclusion="Independent review concluded no impact.",
        status="approved", created_by=10, reviewed_by=11,
        reviewed_at=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.review_conclusion = "Altered after approval."
    with pytest.raises(ValueError, match="complete one-time pending review transition"):
        _guard_method_change_assessment_update(None, None, item)
    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_method_change_assessment_delete(None, None, item)


def test_method_change_impact_assessment_rejects_partial_review_and_scope_changes():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.method_change_impact import (
        MethodChangeImpactAssessment, _guard_method_change_assessment_update,
    )

    item = MethodChangeImpactAssessment(
        id=33, change_code="MCH-GUARD-033", method_document_id=7,
        from_version="1.0", to_version="2.0",
        change_summary="Controlled procedure revision.",
        technical_change_details={"changed_steps": ["measurement"]},
        impact_evaluation="Evaluate effect on methods, records and reports.",
        evidence_references=["diff.pdf"], affected_template_ids=[1],
        affected_task_ids=[2], affected_report_ids=[3],
        status="pending", created_by=10,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.affected_task_ids = [2, 4]
    with pytest.raises(ValueError, match="snapshot are immutable"):
        _guard_method_change_assessment_update(None, None, item)

    set_committed_value(item, "affected_task_ids", [2])
    item.review_conclusion = "Only a partial review update."
    item.reviewed_by = 11
    item.reviewed_at = datetime(2026, 12, 9, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="complete one-time pending review transition"):
        _guard_method_change_assessment_update(None, None, item)



def test_method_change_assessment_orm_insert_requires_pending_complete_snapshot():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.method_change_impact import _validate_method_change_assessment_insert

    base = dict(
        method_document_id=7, created_by=3, change_code="MCH-ORM-001",
        from_version="1.0", to_version="2.0",
        change_summary="Revise optocoupler electrical test conditions.",
        technical_change_details={"changed_parameters": ["temperature"]},
        impact_evaluation="Evaluate affected test templates, tasks, reports and measurement validity.",
        evidence_references=["revision-diff.pdf"],
        affected_template_ids=[1, 2], affected_task_ids=[3], affected_report_ids=[4],
        status="pending", proposed_disposition=None, review_conclusion=None,
        reviewed_by=None, reviewed_at=None, created_at=datetime.now(timezone.utc),
    )
    _validate_method_change_assessment_insert(None, object(), SimpleNamespace(**base))
    for field, value in (
        ("method_document_id", True), ("created_by", 0), ("status", "approved"),
        ("to_version", "1.0"), ("affected_task_ids", [3, True]),
        ("affected_report_ids", [4, 4]), ("evidence_references", [" ", "x"]),
        ("reviewed_by", 9), ("created_at", datetime(2026, 12, 1)),
    ):
        with pytest.raises(ValueError):
            _validate_method_change_assessment_insert(
                None, object(), SimpleNamespace(**{**base, field: value})
            )


def test_method_change_event_orm_insert_matches_persisted_parent_and_actor():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.method_change_impact import _validate_method_change_event_insert

    class Result:
        def mappings(self): return self
        def first(self):
            return {
                "status": "approved", "created_by": 3, "reviewed_by": 4,
                "proposed_disposition": "revalidation_required",
                "from_version": "1.0", "to_version": "2.0",
            }

    class Connection:
        def execute(self, *args, **kwargs): return Result()

    event = SimpleNamespace(
        assessment_id=8, actor_id=4, event_type="impact_assessment_reviewed",
        details={"disposition": "revalidation_required", "review_conclusion": "Independent approval."},
        created_at=datetime.now(timezone.utc),
    )
    _validate_method_change_event_insert(None, Connection(), event)

    event.actor_id = 3
    with pytest.raises(ValueError, match="independent reviewer"):
        _validate_method_change_event_insert(None, Connection(), event)

    event.actor_id = 4
    event.details = {"disposition": "no_impact"}
    with pytest.raises(ValueError, match="disposition must match"):
        _validate_method_change_event_insert(None, Connection(), event)


def test_method_change_event_orm_insert_rejects_naive_timestamp_and_bool_ids():
    from datetime import datetime
    from types import SimpleNamespace
    from app.models.method_change_impact import _validate_method_change_event_insert

    class Connection:
        def execute(self, *args, **kwargs):
            raise AssertionError("Invalid event must be rejected before parent lookup")

    payload = SimpleNamespace(
        assessment_id=True, actor_id=3, event_type="impact_assessment_created",
        details={"from_version": "1.0", "to_version": "2.0"},
        created_at=datetime(2026, 12, 1),
    )
    with pytest.raises(ValueError, match="positive integer"):
        _validate_method_change_event_insert(None, Connection(), payload)
    payload.assessment_id = 8
    with pytest.raises(ValueError, match="timezone-aware"):
        _validate_method_change_event_insert(None, Connection(), payload)
