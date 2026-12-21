"""Personnel competence and authorization records."""

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, event, inspect
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PersonnelAuthorization(Base):
    __tablename__ = "personnel_authorizations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    test_type: Mapped[str] = mapped_column(String(120), index=True)
    method_code: Mapped[str] = mapped_column(String(120), index=True)
    scope_description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    authorized_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    evidence_reference: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PersonnelCompetenceAssessment(Base):
    """Append-only competence evidence for a defined test method and person."""
    __tablename__ = "personnel_competence_assessments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    test_type: Mapped[str] = mapped_column(String(120), index=True)
    method_code: Mapped[str] = mapped_column(String(120), index=True)
    assessment_type: Mapped[str] = mapped_column(String(40))
    outcome: Mapped[str] = mapped_column(String(30), index=True)
    assessment_notes: Mapped[str] = mapped_column(Text)
    evidence_reference: Mapped[str] = mapped_column(String(500))
    assessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    review_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assessor_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

from sqlalchemy import event

def _personnel_positive_id(value, field_name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")


def _personnel_aware(value, field_name):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


def _validate_competence_assessment_insert(mapper, connection, target):
    from sqlalchemy import text
    _personnel_positive_id(target.user_id, "user_id")
    _personnel_positive_id(target.assessor_id, "assessor_id")
    if target.user_id == target.assessor_id:
        raise ValueError("Personnel competence assessor must be independent of the assessed user")
    for field in ("test_type", "method_code", "assessment_notes", "evidence_reference"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if target.assessment_type not in {"training", "practical", "witness", "proficiency", "periodic_review"}:
        raise ValueError("Invalid personnel competence assessment_type")
    if target.outcome not in {"competent", "not_yet_competent", "restricted"}:
        raise ValueError("Invalid personnel competence outcome")
    if len(target.assessment_notes) < 20 or len(target.evidence_reference) < 3:
        raise ValueError("Personnel competence assessment requires substantive notes and traceable evidence")
    target.assessed_at = target.assessed_at or utcnow()
    _personnel_aware(target.assessed_at, "assessed_at")
    now = utcnow()
    if target.assessed_at.astimezone(timezone.utc) > now:
        raise ValueError("assessed_at cannot be in the future")
    if target.review_due_at is not None:
        _personnel_aware(target.review_due_at, "review_due_at")
        if target.review_due_at.astimezone(timezone.utc) <= target.assessed_at.astimezone(timezone.utc):
            raise ValueError("review_due_at must be later than assessed_at")
    target.created_at = target.created_at or utcnow()
    _personnel_aware(target.created_at, "created_at")
    if target.created_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("created_at cannot be in the future")
    user = connection.execute(
        text("SELECT is_active FROM users WHERE id = :id"), {"id": target.user_id}
    ).mappings().first()
    if user is None or not user["is_active"]:
        raise ValueError("Competence assessment requires an active user")
    assessor = connection.execute(
        text("SELECT is_active FROM users WHERE id = :id"), {"id": target.assessor_id}
    ).mappings().first()
    if assessor is None or not assessor["is_active"]:
        raise ValueError("Competence assessment requires an active independent assessor")


def _validate_personnel_authorization_insert(mapper, connection, target):
    from sqlalchemy import text
    _personnel_positive_id(target.user_id, "user_id")
    _personnel_positive_id(target.authorized_by, "authorized_by")
    if target.user_id == target.authorized_by:
        raise ValueError("Personnel authorization issuer must be independent of the authorized user")
    for field in ("test_type", "method_code", "scope_description"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    target.status = target.status or "active"
    if target.status != "active":
        raise ValueError("New personnel authorization must start active")
    _personnel_aware(target.valid_from, "valid_from")
    if target.valid_until is not None:
        _personnel_aware(target.valid_until, "valid_until")
        if target.valid_until.astimezone(timezone.utc) <= target.valid_from.astimezone(timezone.utc):
            raise ValueError("valid_until must be later than valid_from")
    if target.evidence_reference is not None:
        if not isinstance(target.evidence_reference, str):
            raise ValueError("evidence_reference must be text")
        target.evidence_reference = target.evidence_reference.strip() or None
    target.created_at = target.created_at or utcnow()
    _personnel_aware(target.created_at, "created_at")
    now = utcnow()
    user = connection.execute(
        text("SELECT is_active FROM users WHERE id = :id"), {"id": target.user_id}
    ).mappings().first()
    if user is None or not user["is_active"]:
        raise ValueError("Personnel authorization requires an active user")
    issuer = connection.execute(
        text("SELECT is_active FROM users WHERE id = :id"), {"id": target.authorized_by}
    ).mappings().first()
    if issuer is None or not issuer["is_active"]:
        raise ValueError("Personnel authorization requires an active independent issuer")
    assessment = connection.execute(
        text("SELECT outcome, assessed_at, review_due_at FROM personnel_competence_assessments WHERE user_id = :user_id AND test_type = :test_type AND method_code = :method_code ORDER BY assessed_at DESC, id DESC LIMIT 1"),
        {"user_id": target.user_id, "test_type": target.test_type, "method_code": target.method_code},
    ).mappings().first()
    if assessment is None or assessment["outcome"] != "competent":
        raise ValueError("Personnel authorization requires a current competent assessment")
    assessed_at = assessment["assessed_at"]
    if assessed_at.tzinfo is None:
        raise ValueError("Competence assessment timestamp must be timezone-aware")
    if assessed_at.astimezone(timezone.utc) > now or assessed_at.astimezone(timezone.utc) > target.valid_from.astimezone(timezone.utc):
        raise ValueError("Competence assessment must precede the authorization effective period")
    review_due = assessment["review_due_at"]
    if review_due is not None:
        if review_due.tzinfo is None or review_due.astimezone(timezone.utc) <= now or target.valid_from.astimezone(timezone.utc) >= review_due.astimezone(timezone.utc):
            raise ValueError("Competence assessment must remain current throughout the authorization start")
    overlapping = connection.execute(
        text("SELECT id FROM personnel_authorizations WHERE user_id = :user_id AND test_type = :test_type AND method_code = :method_code AND status = 'active' AND (valid_until IS NULL OR valid_until > :valid_from) AND (CAST(:valid_until AS TIMESTAMP WITH TIME ZONE) IS NULL OR valid_from < CAST(:valid_until AS TIMESTAMP WITH TIME ZONE)) LIMIT 1"),
        {"user_id": target.user_id, "test_type": target.test_type, "method_code": target.method_code,
         "valid_from": target.valid_from, "valid_until": target.valid_until},
    ).first()
    if overlapping is not None:
        raise ValueError("Personnel authorization period overlaps an existing active authorization")


def _block_competence_assessment_mutation(mapper, connection, target):
    raise ValueError("PersonnelCompetenceAssessment is append-only; create a new assessment")

def _block_competence_assessment_delete(mapper, connection, target):
    raise ValueError("PersonnelCompetenceAssessment is append-only and cannot be deleted")

event.listen(PersonnelCompetenceAssessment, "before_update", _block_competence_assessment_mutation)
event.listen(PersonnelCompetenceAssessment, "before_delete", _block_competence_assessment_delete)


def _guard_authorization_update(mapper, connection, target):
    state = inspect(target)
    status_history = state.attrs.status.history
    if not status_history.has_changes() or status_history.deleted != ["active"] or status_history.added != ["revoked"]:
        raise ValueError("PersonnelAuthorization only permits active-to-revoked transitions")
    changed_fields = [attribute.key for attribute in state.attrs if attribute.history.has_changes() and attribute.key != "status"]
    if changed_fields:
        raise ValueError("PersonnelAuthorization identity and authorization scope are immutable")


def _block_authorization_delete(mapper, connection, target):
    raise ValueError("PersonnelAuthorization is retained as historical evidence and cannot be deleted")


event.listen(PersonnelAuthorization, "before_update", _guard_authorization_update)
event.listen(PersonnelAuthorization, "before_delete", _block_authorization_delete)


event.listen(PersonnelCompetenceAssessment, "before_insert", _validate_competence_assessment_insert)
event.listen(PersonnelAuthorization, "before_insert", _validate_personnel_authorization_insert)
