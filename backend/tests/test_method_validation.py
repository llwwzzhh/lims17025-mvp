from pydantic import ValidationError
import pytest
from app.schemas_method_validation import MethodValidationCreate,MethodValidationReview


def test_method_validation_audit_details_capture_protocol_and_decision_evidence():
    from types import SimpleNamespace
    from app.api.method_validations import _method_validation_audit_details

    item = SimpleNamespace(
        validation_code="MV-OPTO-010", method_document_id=8,
        method_version="2.1", activity_type="validation",
        intended_use="Validate optocoupler electrical testing.",
        product_family="Optocoupler", test_stage="electrical",
        characteristics={"linearity": "range study"},
        acceptance_criteria={"linearity": "within limit"},
        protocol_reference="PRO-010", evidence_references=["raw.csv"],
    )
    details = _method_validation_audit_details(
        item, status="approved", conclusion="Criteria met after independent review."
    )
    assert details["method_document_id"] == 8
    assert details["evidence_references"] == ["raw.csv"]
    assert details["acceptance_criteria"]["linearity"] == "within limit"
    assert details["status"] == "approved"
    assert details["conclusion"] == "Criteria met after independent review."



def test_method_validation_requires_protocol_criteria_and_evidence():
    payload=MethodValidationCreate(validation_code="MV-OPTO-001",method_document_id=1,method_version="2.0",activity_type="verification",intended_use="Verify the laboratory method for optocoupler reliability testing.",product_family="Optocoupler",test_stage="reliability",characteristics={"repeatability":"precision study"},acceptance_criteria={"repeatability":"within predefined limit"},protocol_reference="PRO-MV-001 rev A",evidence_references=["raw-data.csv","validation-report.pdf"])
    assert payload.activity_type=="verification"
    with pytest.raises(ValidationError):
        MethodValidationCreate(**{**payload.model_dump(),"evidence_references":[" ",""]})

def test_method_review_requires_independent_review_conclusion():
    MethodValidationReview(status="approved",conclusion="Evidence reviewed and method meets the documented intended use.")
    with pytest.raises(ValidationError):
        MethodValidationReview(status="approved",conclusion="ok")
    with pytest.raises(ValidationError):
        MethodValidationReview(status="pending",conclusion="A sufficiently detailed review conclusion.")


def test_method_validation_and_source_document_queries_use_row_locks():
    from sqlalchemy.dialects import postgresql
    from app.api.method_validations import (
        _locked_method_document_query,
        _locked_method_validation_query,
    )

    for statement, table in (
        (_locked_method_document_query(7), "controlled_documents"),
        (_locked_method_validation_query(9), "method_validations"),
    ):
        sql = str(statement.compile(dialect=postgresql.dialect())).lower()
        assert "for update" in sql
        assert table in sql


def test_method_validation_code_is_database_unique():
    from app.models.method_validation import MethodValidation

    constraint_columns = {
        tuple(constraint.columns.keys())
        for constraint in MethodValidation.__table__.constraints
        if getattr(constraint, "unique", False)
    }
    unique_indexes = {
        (index.columns.keys()[0],)
        for index in MethodValidation.__table__.indexes
        if index.unique
    }
    assert ("validation_code",) in constraint_columns | unique_indexes


def test_method_validation_rejects_whitespace_only_required_text():
    payload = {
        "validation_code": "MV-OPTO-002", "method_document_id": 1,
        "method_version": "2.0", "activity_type": "validation",
        "intended_use": "Validate optocoupler electrical test method under the intended range.",
        "product_family": "Optocoupler", "test_stage": "electrical",
        "characteristics": {"linearity": "evaluate across measurement range"},
        "acceptance_criteria": {"linearity": "within approved tolerance"},
        "protocol_reference": "PRO-MV-002", "evidence_references": ["raw-data.csv"],
    }
    from pydantic import ValidationError
    for field in ("validation_code", "method_version", "intended_use", "product_family", "test_stage", "protocol_reference"):
        with pytest.raises(ValidationError):
            MethodValidationCreate(**{**payload, field: "   "})


def test_method_validation_protocol_evidence_cannot_be_changed_or_deleted():
    from app.models.method_validation import (
        MethodValidation,
        _block_method_validation_delete,
        _guard_method_validation_update,
    )

    item = MethodValidation(
        id=1, validation_code="MV-IMM-001", method_document_id=2,
        method_version="1.0", activity_type="verification",
        intended_use="Verify the optocoupler electrical test method.",
        product_family="Optocoupler", test_stage="electrical",
        characteristics={"repeatability": "study"},
        acceptance_criteria={"repeatability": "within limit"},
        protocol_reference="PRO-001", evidence_references=["raw.csv"],
        status="draft", created_by=10,
    )
    from sqlalchemy.orm.attributes import set_committed_value
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.evidence_references = ["changed.csv"]
    with pytest.raises(ValueError, match="protocol and evidence are immutable"):
        _guard_method_validation_update(None, None, item)
    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_method_validation_delete(None, None, item)


def test_method_validation_review_is_one_time_and_independent():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.method_validation import MethodValidation, _guard_method_validation_update

    item = MethodValidation(
        id=2, validation_code="MV-IMM-002", method_document_id=2,
        method_version="1.0", activity_type="verification",
        intended_use="Verify the optocoupler reliability test method.",
        product_family="Optocoupler", test_stage="reliability",
        characteristics={"repeatability": "study"},
        acceptance_criteria={"repeatability": "within limit"},
        protocol_reference="PRO-002", evidence_references=["raw.csv"],
        status="draft", created_by=10,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.status = "approved"
    item.conclusion = "Evidence reviewed and method meets the documented intended use."
    item.reviewed_by = 11
    item.reviewed_at = datetime(2026, 12, 5, tzinfo=timezone.utc)
    _guard_method_validation_update(None, None, item)
    # Simulate the ORM state after the approved review has been committed.
    for name in ("status", "conclusion", "reviewed_by", "reviewed_at"):
        set_committed_value(item, name, getattr(item, name))
    item.status = "rejected"
    with pytest.raises(ValueError, match="complete one-time draft review transition"):
        _guard_method_validation_update(None, None, item)


def test_method_validation_acceptance_criteria_must_cover_each_characteristic():
    payload = {
        "validation_code": "MV-OPTO-003", "method_document_id": 1,
        "method_version": "2.0", "activity_type": "validation",
        "intended_use": "Validate optocoupler electrical test method over the intended range.",
        "product_family": "Optocoupler", "test_stage": "electrical",
        "characteristics": {
            "repeatability": "Evaluate repeatability across repeated measurements.",
            "linearity": "Evaluate response across the measurement range.",
        },
        "acceptance_criteria": {"repeatability": "Within the approved repeatability limit."},
        "protocol_reference": "PRO-MV-003",
        "evidence_references": ["raw-data.csv"],
    }
    with pytest.raises(ValidationError, match="cover exactly"):
        MethodValidationCreate(**payload)


def test_method_validation_rejects_duplicate_evidence_references_and_blank_criteria():
    payload = {
        "validation_code": "MV-OPTO-004", "method_document_id": 1,
        "method_version": "2.0", "activity_type": "verification",
        "intended_use": "Verify optocoupler reliability test method for intended use.",
        "product_family": "Optocoupler", "test_stage": "reliability",
        "characteristics": {"repeatability": "Evaluate repeated measurements."},
        "acceptance_criteria": {"repeatability": "Within approved limits."},
        "protocol_reference": "PRO-MV-004",
        "evidence_references": ["raw-data.csv", " RAW-DATA.CSV "],
    }
    with pytest.raises(ValidationError, match="must be unique"):
        MethodValidationCreate(**payload)
    payload["evidence_references"] = ["raw-data.csv"]
    payload["acceptance_criteria"] = {"repeatability": " "}
    with pytest.raises(ValidationError, match="non-empty acceptance"):
        MethodValidationCreate(**payload)


def test_method_validation_cannot_edit_review_conclusion_after_approval():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.method_validation import MethodValidation, _guard_method_validation_update

    item = MethodValidation(
        id=3, validation_code="MV-IMM-003", method_document_id=2,
        method_version="1.0", activity_type="verification",
        intended_use="Verify the optocoupler reliability test method.",
        product_family="Optocoupler", test_stage="reliability",
        characteristics={"repeatability": "study"},
        acceptance_criteria={"repeatability": "within limit"},
        protocol_reference="PRO-003", evidence_references=["raw.csv"],
        status="approved", conclusion="Original independent review conclusion.",
        created_by=10, reviewed_by=11,
        reviewed_at=datetime(2026, 12, 5, tzinfo=timezone.utc),
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.conclusion = "Altered conclusion after approval."
    with pytest.raises(ValueError, match="complete one-time draft review transition"):
        _guard_method_validation_update(None, None, item)


def test_method_validation_cannot_change_review_metadata_without_status_transition():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.method_validation import MethodValidation, _guard_method_validation_update

    item = MethodValidation(
        id=4, validation_code="MV-IMM-004", method_document_id=2,
        method_version="1.0", activity_type="verification",
        intended_use="Verify the optocoupler reliability test method.",
        product_family="Optocoupler", test_stage="reliability",
        characteristics={"repeatability": "study"},
        acceptance_criteria={"repeatability": "within limit"},
        protocol_reference="PRO-004", evidence_references=["raw.csv"],
        status="draft", created_by=10,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.conclusion = "A review conclusion that should not be added before a status transition."
    item.reviewed_by = 11
    item.reviewed_at = datetime(2026, 12, 5, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="complete one-time draft review transition"):
        _guard_method_validation_update(None, None, item)

def test_method_validation_document_reference_must_be_positive_non_boolean_integer():
    payload = {
        "validation_code": "MV-OPTO-REF-001", "method_document_id": 1,
        "method_version": "2.0", "activity_type": "validation",
        "intended_use": "Validate optocoupler electrical test method under the intended range.",
        "product_family": "Optocoupler", "test_stage": "electrical",
        "characteristics": {"linearity": "evaluate across measurement range"},
        "acceptance_criteria": {"linearity": "within approved tolerance"},
        "protocol_reference": "PRO-MV-REF-001", "evidence_references": ["raw-data.csv"],
    }
    for invalid in (True, False, 0, -1):
        with pytest.raises(ValidationError):
            MethodValidationCreate(**{**payload, "method_document_id": invalid})


def test_method_validation_orm_guard_requires_timezone_and_positive_independent_reviewer():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.method_validation import MethodValidation, _guard_method_validation_update

    def make_review(*, reviewer_id, reviewed_at):
        item = MethodValidation(
            status="draft", conclusion=None, created_by=10,
            reviewed_by=None, reviewed_at=None,
        )
        for name in ("status", "conclusion", "created_by", "reviewed_by", "reviewed_at"):
            set_committed_value(item, name, getattr(item, name))
        item.status = "approved"
        item.conclusion = "Independent review completed."
        item.reviewed_by = reviewer_id
        item.reviewed_at = reviewed_at
        return item

    _guard_method_validation_update(
        None, None,
        make_review(
            reviewer_id=11,
            reviewed_at=datetime(2026, 12, 10, 10, tzinfo=timezone.utc),
        ),
    )
    for reviewer_id, reviewed_at in (
        (10, datetime(2026, 12, 10, 10, tzinfo=timezone.utc)),
        (True, datetime(2026, 12, 10, 10, tzinfo=timezone.utc)),
        (0, datetime(2026, 12, 10, 10, tzinfo=timezone.utc)),
        (11, datetime(2026, 12, 10, 10)),
    ):
        with pytest.raises(ValueError, match="review requires|cannot review"):
            _guard_method_validation_update(
                None, None,
                make_review(reviewer_id=reviewer_id, reviewed_at=reviewed_at),
            )



def test_method_validation_orm_insert_requires_draft_protocol_and_traceable_evidence():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.method_validation import _validate_method_validation_insert

    base = dict(
        method_document_id=2, created_by=3, validation_code="MV-OPTO-ORM-001",
        method_version="1.0", activity_type="validation",
        intended_use="Validate the optocoupler electrical test method.",
        product_family="Optocoupler", test_stage="electrical",
        characteristics={"linearity": "Evaluate across the measurement range."},
        acceptance_criteria={"linearity": "Remain within the approved tolerance."},
        protocol_reference="PRO-MV-001", evidence_references=["raw-data.csv"],
        status="draft", conclusion=None, reviewed_by=None, reviewed_at=None,
        created_at=datetime.now(timezone.utc),
    )

    class Connection:
        pass

    _validate_method_validation_insert(None, Connection(), SimpleNamespace(**base))
    for field, value in (
        ("method_document_id", True), ("created_by", 0),
        ("status", "approved"), ("test_stage", "ATE"),
        ("reviewed_by", 4), ("created_at", datetime(2026, 12, 1)),
        ("evidence_references", ["raw-data.csv", " RAW-DATA.CSV "]),
        ("acceptance_criteria", {}),
    ):
        with pytest.raises(ValueError):
            _validate_method_validation_insert(
                None, Connection(), SimpleNamespace(**{**base, field: value})
            )


def test_method_validation_orm_insert_rejects_incomplete_characteristic_coverage():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.method_validation import _validate_method_validation_insert

    payload = SimpleNamespace(
        method_document_id=2, created_by=3, validation_code="MV-OPTO-ORM-002",
        method_version="1.0", activity_type="verification",
        intended_use="Verify the optocoupler reliability method.",
        product_family="Optocoupler", test_stage="reliability",
        characteristics={"repeatability": "Evaluate repeatability.", "linearity": "Evaluate linearity."},
        acceptance_criteria={"repeatability": "Within approved limits."},
        protocol_reference="PRO-MV-002", evidence_references=["validation-report.pdf"],
        status="draft", conclusion=None, reviewed_by=None, reviewed_at=None,
        created_at=datetime.now(timezone.utc),
    )
    with pytest.raises(ValueError, match="cover exactly"):
        _validate_method_validation_insert(None, object(), payload)
