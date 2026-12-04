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
