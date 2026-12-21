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


def _external_result_positive_id(value, field_name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")


def _external_result_aware(value, field_name):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


def _validate_external_submission_insert(mapper, connection, target):
    import re
    from sqlalchemy import text
    for field in ("task_id", "provider_id", "received_by"):
        _external_result_positive_id(getattr(target, field, None), field)
    for field in ("report_number", "archive_reference", "file_name", "result_summary"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if not re.fullmatch(r"[0-9a-fA-F]{64}", target.file_sha256 or ""):
        raise ValueError("file_sha256 must be a 64-character hexadecimal SHA-256 digest")
    target.file_sha256 = target.file_sha256.lower()
    _external_result_aware(target.report_date, "report_date")
    target.received_at = target.received_at or utcnow()
    _external_result_aware(target.received_at, "received_at")
    task = connection.execute(
        text("SELECT status, external_provider_id FROM test_tasks WHERE id = :id"),
        {"id": target.task_id},
    ).mappings().first()
    if task is None or task["status"] != "in_progress" or task["external_provider_id"] != target.provider_id:
        raise ValueError("External result submission must match an in-progress task and its assigned provider")


def _validate_external_review_insert(mapper, connection, target):
    from sqlalchemy import text
    _external_result_positive_id(target.submission_id, "submission_id")
    _external_result_positive_id(target.reviewed_by, "reviewed_by")
    if target.decision not in {"accepted", "rejected"}:
        raise ValueError("External result review decision must be accepted or rejected")
    if not isinstance(target.review_notes, str) or not target.review_notes.strip():
        raise ValueError("External result review requires substantive notes")
    target.review_notes = target.review_notes.strip()
    target.reviewed_at = target.reviewed_at or utcnow()
    _external_result_aware(target.reviewed_at, "reviewed_at")
    submission = connection.execute(
        text("SELECT s.received_by, f.id AS file_id FROM external_test_result_submissions s LEFT JOIN external_test_result_files f ON f.submission_id = s.id WHERE s.id = :id"),
        {"id": target.submission_id},
    ).mappings().first()
    if submission is None:
        raise ValueError("External result review requires an existing submission")
    if submission["file_id"] is None:
        raise ValueError("External result review requires a server-verified archived report file")
    if target.reviewed_by == submission["received_by"]:
        raise ValueError("External result reviewer must be independent from the receiver")


def _validate_external_deadline_event_insert(mapper, connection, target):
    from sqlalchemy import text
    _external_result_positive_id(target.task_id, "task_id")
    _external_result_positive_id(target.changed_by, "changed_by")
    if not isinstance(target.change_reason, str) or not target.change_reason.strip():
        raise ValueError("External delivery deadline change requires a reason")
    target.change_reason = target.change_reason.strip()
    _external_result_aware(target.new_due_at, "new_due_at")
    if target.previous_due_at is not None:
        _external_result_aware(target.previous_due_at, "previous_due_at")
    target.changed_at = target.changed_at or utcnow()
    _external_result_aware(target.changed_at, "changed_at")
    task = connection.execute(
        text("SELECT status, external_provider_id, external_due_at FROM test_tasks WHERE id = :id"),
        {"id": target.task_id},
    ).mappings().first()
    if task is None or task["external_provider_id"] is None or task["status"] not in {"planned", "in_progress"}:
        raise ValueError("External deadline event requires an active outsourced task")
    if task["external_due_at"] != target.previous_due_at:
        raise ValueError("External deadline event previous value must match the persisted task deadline")


def _validate_external_nc_link_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("submission_id", "nonconformity_id", "linked_by"):
        _external_result_positive_id(getattr(target, field, None), field)
    if not isinstance(target.rationale, str) or len(target.rationale.strip()) < 5:
        raise ValueError("External result nonconformity link requires a substantive rationale")
    target.rationale = target.rationale.strip()
    target.linked_at = target.linked_at or utcnow()
    _external_result_aware(target.linked_at, "linked_at")
    submission = connection.execute(
        text("SELECT task_id FROM external_test_result_submissions WHERE id = :id"),
        {"id": target.submission_id},
    ).mappings().first()
    nc = connection.execute(
        text("SELECT task_id FROM nonconformities WHERE id = :id"),
        {"id": target.nonconformity_id},
    ).mappings().first()
    if submission is None or nc is None or nc["task_id"] != submission["task_id"]:
        raise ValueError("External result nonconformity link must reference the same test task")


def _validate_external_result_file_insert(mapper, connection, target):
    from pathlib import PurePosixPath
    from sqlalchemy import text
    for field in ("submission_id", "uploaded_by"):
        _external_result_positive_id(getattr(target, field, None), field)
    if not isinstance(target.storage_key, str) or not target.storage_key.strip() or "/" in target.storage_key or "\\" in target.storage_key or target.storage_key in {".", ".."}:
        raise ValueError("External result storage_key must be a safe single path component")
    if not isinstance(target.file_name, str) or not target.file_name.strip() or PurePosixPath(target.file_name).name != target.file_name:
        raise ValueError("External result file_name must be a safe basename")
    if not isinstance(target.content_type, str) or not target.content_type.strip():
        raise ValueError("External result content_type cannot be blank")
    if type(target.size_bytes) is not int or target.size_bytes <= 0:
        raise ValueError("External result size_bytes must be a positive integer")
    if not isinstance(target.sha256, str) or len(target.sha256) != 64 or any(c not in "0123456789abcdefABCDEF" for c in target.sha256):
        raise ValueError("External result file sha256 must be a 64-character hexadecimal digest")
    target.sha256 = target.sha256.lower()
    target.uploaded_at = target.uploaded_at or utcnow()
    _external_result_aware(target.uploaded_at, "uploaded_at")
    submission = connection.execute(
        text("SELECT file_name, file_sha256 FROM external_test_result_submissions WHERE id = :id"),
        {"id": target.submission_id},
    ).mappings().first()
    if submission is None or target.file_name != submission["file_name"] or target.sha256 != submission["file_sha256"]:
        raise ValueError("Archived external result file must match the immutable submission filename and SHA-256")


def _immutable_external_result(mapper, connection, target):
    raise ValueError("External test result records are append-only")


event.listen(ExternalTestResultSubmission, "before_insert", _validate_external_submission_insert)
event.listen(ExternalTestResultSubmission, "before_update", _immutable_external_result)
event.listen(ExternalTestResultSubmission, "before_delete", _immutable_external_result)
event.listen(ExternalTestResultReview, "before_insert", _validate_external_review_insert)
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


event.listen(ExternalTaskDeliveryDeadlineEvent, "before_insert", _validate_external_deadline_event_insert)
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


event.listen(ExternalTestResultNonconformityLink, "before_insert", _validate_external_nc_link_insert)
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


event.listen(ExternalTestResultFile, "before_insert", _validate_external_result_file_insert)
event.listen(ExternalTestResultFile, "before_update", _immutable_external_result)
event.listen(ExternalTestResultFile, "before_delete", _immutable_external_result)
