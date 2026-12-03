"""Immutable external laboratory test result submissions and independent reviews."""
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, BigInteger, event
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ExternalTestResultSubmission(Base):
    __tablename__ = "external_test_result_submissions"
    __table_args__ = (UniqueConstraint("task_id", "report_number", name="uq_external_result_task_report"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("test_tasks.id", ondelete="RESTRICT"), index=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("laboratory_external_providers.id", ondelete="RESTRICT"), index=True)
    report_number: Mapped[str] = mapped_column(String(120))
    report_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    archive_reference: Mapped[str] = mapped_column(String(500))
    file_name: Mapped[str] = mapped_column(String(255))
    file_sha256: Mapped[str] = mapped_column(String(64))
    result_summary: Mapped[str] = mapped_column(Text)
    received_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ExternalTestResultReview(Base):
    __tablename__ = "external_test_result_reviews"
    __table_args__ = (UniqueConstraint("submission_id", name="uq_external_result_review_submission"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("external_test_result_submissions.id", ondelete="RESTRICT"), index=True)
    decision: Mapped[str] = mapped_column(String(20))
    review_notes: Mapped[str] = mapped_column(Text)
    reviewed_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _immutable_external_result(mapper, connection, target):
    raise ValueError("External test result records are append-only")


event.listen(ExternalTestResultSubmission, "before_update", _immutable_external_result)
event.listen(ExternalTestResultSubmission, "before_delete", _immutable_external_result)
event.listen(ExternalTestResultReview, "before_update", _immutable_external_result)
event.listen(ExternalTestResultReview, "before_delete", _immutable_external_result)


class ExternalTaskDeliveryDeadlineEvent(Base):
    """Append-only history of outsourced task delivery deadline changes."""
    __tablename__ = "external_task_delivery_deadline_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("test_tasks.id", ondelete="RESTRICT"), index=True)
    previous_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    new_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    change_reason: Mapped[str] = mapped_column(Text)
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


event.listen(ExternalTaskDeliveryDeadlineEvent, "before_update", _immutable_external_result)
event.listen(ExternalTaskDeliveryDeadlineEvent, "before_delete", _immutable_external_result)


class ExternalTestResultNonconformityLink(Base):
    """Immutable link from an outsourced report submission to a laboratory NC."""
    __tablename__ = "external_test_result_nonconformity_links"
    __table_args__ = (UniqueConstraint("submission_id", "nonconformity_id", name="uq_external_result_nonconformity_link"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("external_test_result_submissions.id", ondelete="RESTRICT"), index=True)
    nonconformity_id: Mapped[int] = mapped_column(ForeignKey("nonconformities.id", ondelete="RESTRICT"), index=True)
    rationale: Mapped[str] = mapped_column(Text)
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


event.listen(ExternalTestResultNonconformityLink, "before_update", _immutable_external_result)
event.listen(ExternalTestResultNonconformityLink, "before_delete", _immutable_external_result)


class ExternalTestResultFile(Base):
    """Immutable server-verified binary attachment for an external report."""
    __tablename__ = "external_test_result_files"
    __table_args__ = (UniqueConstraint("submission_id", name="uq_external_result_file_submission"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("external_test_result_submissions.id", ondelete="RESTRICT"), index=True)
    storage_key: Mapped[str] = mapped_column(String(80), unique=True)
    file_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(160))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


event.listen(ExternalTestResultFile, "before_update", _immutable_external_result)
event.listen(ExternalTestResultFile, "before_delete", _immutable_external_result)
