"""Customer complaints and appeals for an independent testing laboratory."""
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LaboratoryComplaint(Base):
    __tablename__ = "laboratory_complaints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    complaint_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    sample_id: Mapped[int | None] = mapped_column(ForeignKey("samples.id"), index=True)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("reports.id"), index=True)
    laboratory_report_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id"), index=True)
    source: Mapped[str] = mapped_column(String(30), index=True)
    subject: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="received", index=True)
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    investigation_summary: Mapped[str | None] = mapped_column(Text)
    root_cause: Mapped[str | None] = mapped_column(Text)
    corrective_action: Mapped[str | None] = mapped_column(Text)
    proposed_response: Mapped[str | None] = mapped_column(Text)
    response_reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    response_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_review_notes: Mapped[str | None] = mapped_column(Text)
    response_sent_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    response_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_delivery_method: Mapped[str | None] = mapped_column(String(40))
    response_evidence_reference: Mapped[str | None] = mapped_column(String(500))
    closure_notes: Mapped[str | None] = mapped_column(Text)
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryComplaintEvent(Base):
    __tablename__ = "laboratory_complaint_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    complaint_id: Mapped[int] = mapped_column(ForeignKey("laboratory_complaints.id", ondelete="RESTRICT"), index=True)
    action: Mapped[str] = mapped_column(String(40))
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30))
    notes: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class LaboratoryComplaintNonconformity(Base):
    """Traceable many-to-many link between a customer complaint and laboratory NCRs."""
    __tablename__ = "laboratory_complaint_nonconformities"
    __table_args__ = (UniqueConstraint("complaint_id", "nonconformity_id", name="uq_lab_complaint_nonconformity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    complaint_id: Mapped[int] = mapped_column(ForeignKey("laboratory_complaints.id", ondelete="RESTRICT"), index=True)
    nonconformity_id: Mapped[int] = mapped_column(ForeignKey("nonconformities.id", ondelete="RESTRICT"), index=True)
    linkage_reason: Mapped[str] = mapped_column(Text)
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


# Complaint workflow events are the permanent audit trail for each complaint cycle.
from sqlalchemy import event


def _block_complaint_event_mutation(mapper, connection, target):
    raise ValueError("Laboratory complaint events are append-only and cannot be modified")


def _block_complaint_event_delete(mapper, connection, target):
    raise ValueError("Laboratory complaint events are append-only and cannot be deleted")


event.listen(LaboratoryComplaintEvent, "before_update", _block_complaint_event_mutation)
event.listen(LaboratoryComplaintEvent, "before_delete", _block_complaint_event_delete)


def _block_complaint_nonconformity_link_mutation(mapper, connection, target):
    raise ValueError("Laboratory complaint-nonconformity links are append-only and cannot be modified")


def _block_complaint_nonconformity_link_delete(mapper, connection, target):
    raise ValueError("Laboratory complaint-nonconformity links are append-only and cannot be deleted")


event.listen(LaboratoryComplaintNonconformity, "before_update", _block_complaint_nonconformity_link_mutation)
event.listen(LaboratoryComplaintNonconformity, "before_delete", _block_complaint_nonconformity_link_delete)
