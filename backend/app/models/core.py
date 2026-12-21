"""Core LIMS business entities: customers, samples, methods, equipment and tests."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, column, event, func, inspect, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    contact_name: Mapped[str | None] = mapped_column(String(160))
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(40))
    address: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Contract(Base):
    __tablename__ = "contracts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contract_code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    scope: Mapped[str] = mapped_column(Text)
    method_requirements: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    review_status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    review_notes: Mapped[str | None] = mapped_column(Text)
    review_checklist: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Sample(Base):
    __tablename__ = "samples"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    contract_id: Mapped[int] = mapped_column(ForeignKey("contracts.id"), index=True)
    manufacturer: Mapped[str | None] = mapped_column(String(200))
    model: Mapped[str] = mapped_column(String(200), index=True)
    lot_number: Mapped[str | None] = mapped_column(String(120), index=True)
    serial_number: Mapped[str | None] = mapped_column(String(120))
    quantity: Mapped[int] = mapped_column(Integer)
    condition_on_receipt: Mapped[str | None] = mapped_column(Text)
    receipt_status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    current_location: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), default="received", index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


def _validate_sample_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("customer_id", "contract_id", "created_by"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    if not isinstance(target.sample_code, str) or not target.sample_code.strip():
        raise ValueError("sample_code cannot be blank")
    target.sample_code = target.sample_code.strip()
    if not isinstance(target.model, str) or not target.model.strip():
        raise ValueError("sample model cannot be blank")
    target.model = target.model.strip()
    if type(target.quantity) is not int or target.quantity <= 0:
        raise ValueError("sample quantity must be a positive integer")
    for field in ("manufacturer", "lot_number", "serial_number", "condition_on_receipt", "current_location"):
        value = getattr(target, field, None)
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"{field} must be text")
            setattr(target, field, value.strip() or None)
    target.status = target.status or "received"
    target.receipt_status = target.receipt_status or "pending"
    if target.status != "received" or target.receipt_status != "pending":
        raise ValueError("New samples must start received and pending receipt inspection")
    target.received_at = target.received_at or utcnow()
    if target.received_at.tzinfo is None or target.received_at.utcoffset() is None:
        raise ValueError("received_at must be timezone-aware")
    contract = connection.execute(
        text("SELECT customer_id, review_status FROM contracts WHERE id = :id"),
        {"id": target.contract_id},
    ).mappings().first()
    if contract is None or contract["customer_id"] != target.customer_id or contract["review_status"] != "accepted":
        raise ValueError("Sample must reference an accepted contract belonging to the selected customer")


def _block_sample_delete(mapper, connection, target):
    raise ValueError("Samples are traceability roots and cannot be deleted")


def _guard_sample_identity_update(mapper, connection, target) -> None:
    state = inspect(target)
    immutable = (
        "sample_code", "customer_id", "contract_id", "manufacturer", "model",
        "lot_number", "serial_number", "quantity", "condition_on_receipt",
        "received_at", "created_by",
    )
    if any(state.attrs[name].history.has_changes() for name in immutable):
        raise ValueError("Sample identity and receipt evidence are immutable; record changes as controlled events")


event.listen(Sample, "before_insert", _validate_sample_insert)
event.listen(Sample, "before_update", _guard_sample_identity_update)
event.listen(Sample, "before_delete", _block_sample_delete)


class SampleEvent(Base):
    __tablename__ = "sample_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id", ondelete="RESTRICT"), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    location: Mapped[str | None] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


def _validate_sample_event_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("sample_id", "actor_user_id"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    allowed = {
        "received", "receipt_inspection", "sample_disposition_rejected",
        "sample_disposition_approved", "sample_returned", "sample_destroyed",
        "sample_aliquot_returned", "sample_aliquot_destroyed",
        "retention_plan_approved",
        "retention_release_requested", "retention_released",
        "retention_release_rejected", "aliquot_prepared", "aliquot_approved",
        "custody_transfer_dispatched", "custody_transfer_accepted",
        "custody_transfer_rejected",
    }
    if target.event_type not in allowed:
        raise ValueError("Unsupported sample timeline event type")
    for field in ("location", "notes"):
        value = getattr(target, field, None)
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"{field} must be text")
            setattr(target, field, value.strip() or None)
    target.occurred_at = target.occurred_at or utcnow()
    if target.occurred_at.tzinfo is None or target.occurred_at.utcoffset() is None:
        raise ValueError("occurred_at must be timezone-aware")
    sample = connection.execute(
        text("SELECT created_by FROM samples WHERE id = :id"),
        {"id": target.sample_id},
    ).mappings().first()
    if sample is None:
        raise ValueError("Sample timeline event requires an existing sample")
    if target.event_type == "received" and target.actor_user_id != sample["created_by"]:
        raise ValueError("Initial sample receipt event actor must match sample registrar")


def _block_sample_event_update(mapper, connection, target) -> None:
    raise ValueError("SampleEvent is append-only; create a new sample timeline event instead")


def _block_sample_event_delete(mapper, connection, target) -> None:
    raise ValueError("SampleEvent is append-only and cannot be deleted")


class ControlledDocument(Base):
    __tablename__ = "controlled_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(240))
    document_type: Mapped[str] = mapped_column(String(40))
    current_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DocumentRetirementRequest(Base):
    """Append-only request and independent decision evidence for document retirement."""
    __tablename__ = "document_retirement_requests"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_document_retirement_request_status"),
        CheckConstraint("length(btrim(reason)) >= 10", name="ck_document_retirement_request_reason"),
        CheckConstraint(
            "replacement_document_id IS NULL OR replacement_document_id <> document_id",
            name="ck_document_retirement_not_self_replacement",
        ),
        CheckConstraint(
            "(status = 'pending' AND decided_by IS NULL AND decided_at IS NULL) OR "
            "(status IN ('approved', 'rejected') AND decided_by IS NOT NULL AND decided_at IS NOT NULL)",
            name="ck_document_retirement_decision_pair",
        ),
        Index(
            "uq_document_retirement_one_pending",
            "document_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_document_retirement_requests_document", "document_id", text("requested_at DESC")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id", ondelete="RESTRICT"))
    reason: Mapped[str] = mapped_column(Text)
    replacement_document_id: Mapped[int | None] = mapped_column(ForeignKey("controlled_documents.id", ondelete="RESTRICT"))
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default=text("'pending'"), nullable=False)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_notes: Mapped[str | None] = mapped_column(Text)


def _validate_document_retirement_request_insert(mapper, connection, target):
    for field in ("document_id", "requested_by"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"Document retirement {field} must be a positive integer")
    if target.replacement_document_id is not None:
        if type(target.replacement_document_id) is not int or target.replacement_document_id <= 0:
            raise ValueError("Replacement document id must be a positive integer")
        if target.replacement_document_id == target.document_id:
            raise ValueError("A document cannot replace itself")
    if not isinstance(target.reason, str) or len(target.reason.strip()) < 10:
        raise ValueError("Document retirement requires a substantive reason")
    target.reason = target.reason.strip()
    if target.status != "pending" or target.decided_by is not None or target.decided_at is not None or target.decision_notes is not None:
        raise ValueError("New document retirement requests must start pending without decision provenance")
    target.requested_at = target.requested_at or utcnow()
    if not isinstance(target.requested_at, datetime) or target.requested_at.tzinfo is None or target.requested_at.utcoffset() is None:
        raise ValueError("Document retirement request timestamp must be timezone-aware")
    if target.requested_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("Document retirement request timestamp cannot be in the future")


def _guard_document_retirement_request_update(mapper, connection, target):
    state = inspect(target)
    changed = {attr.key for attr in state.attrs if attr.history.has_changes()}
    if not changed or not changed.issubset({"status", "decided_by", "decided_at", "decision_notes"}):
        raise ValueError("Document retirement request identity and rationale are immutable")
    status_history = state.attrs.status.history
    old_status = status_history.deleted[0] if status_history.deleted else None
    if not status_history.has_changes() or old_status != "pending" or target.status not in {"approved", "rejected"}:
        raise ValueError("Only a pending document retirement request can receive one decision")
    if type(target.decided_by) is not int or target.decided_by <= 0 or target.decided_by == target.requested_by:
        raise ValueError("Document retirement requires an independent approver")
    if not isinstance(target.decided_at, datetime) or target.decided_at.tzinfo is None or target.decided_at.utcoffset() is None:
        raise ValueError("Document retirement decision timestamp must be timezone-aware")
    decided_at = target.decided_at.astimezone(timezone.utc)
    requested_at = target.requested_at.astimezone(timezone.utc)
    if decided_at < requested_at or decided_at > utcnow():
        raise ValueError("Document retirement decision timestamp must follow the request and cannot be in the future")
    if not isinstance(target.decision_notes, str) or len(target.decision_notes.strip()) < 10:
        raise ValueError("Document retirement decision requires substantive notes")
    target.decision_notes = target.decision_notes.strip()


def _block_document_retirement_request_delete(mapper, connection, target):
    raise ValueError("Document retirement request and decision evidence cannot be deleted")


event.listen(DocumentRetirementRequest, "before_insert", _validate_document_retirement_request_insert)
event.listen(DocumentRetirementRequest, "before_update", _guard_document_retirement_request_update)
event.listen(DocumentRetirementRequest, "before_delete", _block_document_retirement_request_delete)


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version", name="uq_document_versions_document_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id", ondelete="RESTRICT"), index=True)
    version: Mapped[str] = mapped_column(String(40))
    change_summary: Mapped[str] = mapped_column(Text)
    file_reference: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _validate_controlled_document_insert(mapper, connection, target):
    for field in ("document_code", "title", "document_type", "current_version"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Controlled document {field} cannot be blank")
        setattr(target, field, value.strip())
    if target.status != "draft":
        raise ValueError("New controlled documents must start in draft status")
    if type(target.created_by) is not int or target.created_by <= 0:
        raise ValueError("Controlled document created_by must be a positive integer")
    target.created_at = target.created_at or utcnow()
    if not isinstance(target.created_at, datetime) or target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("Controlled document created_at must be timezone-aware")
    if target.created_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("Controlled document created_at cannot be in the future")


def _guard_controlled_document_update(mapper, connection, target):
    state = inspect(target)
    changed = {attr.key for attr in state.attrs if attr.history.has_changes()}
    if not changed or not changed.issubset({"current_version", "status"}):
        raise ValueError("Controlled document identity and creation provenance are immutable")
    if target.status not in {"draft", "active"}:
        raise ValueError("Controlled document status must remain draft or active")
    status_history = state.attrs.status.history
    if status_history.has_changes():
        old_status = status_history.deleted[0] if status_history.deleted else None
        if old_status == "draft" and target.status == "active":
            pass
        elif old_status == "active" and target.status == "draft" and "current_version" in changed:
            pass
        else:
            raise ValueError("Controlled document lifecycle permits activation by approval or return to draft with a new version")
    if "current_version" in changed:
        version_history = state.attrs.current_version.history
        old_version = version_history.deleted[0] if version_history.deleted else None
        if not isinstance(target.current_version, str) or not target.current_version.strip():
            raise ValueError("Controlled document current_version cannot be blank")
        if target.current_version.strip() == old_version:
            raise ValueError("A controlled document revision must use a new version identifier")
        if target.status != "draft":
            raise ValueError("A new controlled document version must return the document to draft status")
        target.current_version = target.current_version.strip()


def _block_controlled_document_delete(mapper, connection, target):
    raise ValueError("Controlled document records cannot be deleted; retire or supersede them through controlled document lifecycle")


def _validate_document_version_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("document_id", "created_by"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"DocumentVersion {field} must be a positive integer")
    for field in ("version", "change_summary"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"DocumentVersion {field} cannot be blank")
        setattr(target, field, value.strip())
    if target.status != "draft":
        raise ValueError("New controlled document versions must start in draft status")
    if target.approved_by is not None or target.approved_at is not None:
        raise ValueError("New controlled document versions cannot contain approval provenance")
    target.created_at = target.created_at or utcnow()
    if not isinstance(target.created_at, datetime) or target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("DocumentVersion created_at must be timezone-aware")
    if target.created_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("DocumentVersion created_at cannot be in the future")
    document = connection.execute(
        text("SELECT id FROM controlled_documents WHERE id = :id"),
        {"id": target.document_id},
    ).first()
    if document is None:
        raise ValueError("DocumentVersion requires an existing controlled document")


def _guard_document_version_update(mapper, connection, target):
    from sqlalchemy import text
    state = inspect(target)
    changed = {attr.key for attr in state.attrs if attr.history.has_changes()}
    if not changed or not changed.issubset({"status", "approved_by", "approved_at"}):
        raise ValueError("Controlled document version content and identity are immutable")
    status_history = state.attrs.status.history
    old_status = status_history.deleted[0] if status_history.deleted else None
    if not status_history.has_changes() or old_status != "draft" or target.status != "approved":
        raise ValueError("Only a draft controlled document version can transition to approved")
    if type(target.approved_by) is not int or target.approved_by <= 0:
        raise ValueError("Document version approver must be a positive integer")
    if target.approved_by == target.created_by:
        raise ValueError("Document version author cannot independently approve the version")
    if not isinstance(target.approved_at, datetime) or target.approved_at.tzinfo is None or target.approved_at.utcoffset() is None:
        raise ValueError("Document version approval timestamp must be timezone-aware")
    if target.approved_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("Document version approval timestamp cannot be in the future")
    if not isinstance(target.created_at, datetime) or target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("Document version creation timestamp must be timezone-aware before approval")
    if target.approved_at.astimezone(timezone.utc) < target.created_at.astimezone(timezone.utc):
        raise ValueError("Document version approval timestamp cannot precede creation")
    document = connection.execute(
        text("SELECT current_version FROM controlled_documents WHERE id = :id"),
        {"id": target.document_id},
    ).first()
    if document is None or document[0] != target.version:
        raise ValueError("Only the current controlled document version can be approved")


def _block_document_version_delete(mapper, connection, target):
    raise ValueError("Controlled document version history is immutable and cannot be deleted")


class Equipment(Base):
    __tablename__ = "equipment"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    model: Mapped[str | None] = mapped_column(String(120))
    serial_number: Mapped[str | None] = mapped_column(String(120))
    location: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), default="available", index=True)
    calibration_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    maintenance_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EquipmentUsageRecord(Base):
    __tablename__ = "equipment_usage_records"
    __table_args__ = (
        UniqueConstraint("task_id", name="uq_equipment_usage_task"),
        Index("ix_equipment_usage_equipment_started", "equipment_id", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"), nullable=False)
    task_id: Mapped[int] = mapped_column(ForeignKey("test_tasks.id", ondelete="RESTRICT"), nullable=False)
    operator_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_status: Mapped[str | None] = mapped_column(String(20))
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)



def _validate_equipment_check_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("equipment_id", "performed_by"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    for field in ("check_type", "observations"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if target.result not in {"pass", "fail", "conditional"}:
        raise ValueError("Invalid equipment check result")
    if target.reviewed_by is not None:
        raise ValueError("New equipment check cannot contain review provenance")
    target.checked_at = target.checked_at or utcnow()
    if target.checked_at.tzinfo is None or target.checked_at.utcoffset() is None:
        target.checked_at = target.checked_at.replace(tzinfo=timezone.utc)
    if target.checked_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("Equipment check timestamp cannot be in the future")
    equipment = connection.execute(
        text("SELECT id FROM equipment WHERE id = :id"), {"id": target.equipment_id}
    ).first()
    if equipment is None:
        raise ValueError("Equipment check requires an existing equipment item")


def _validate_equipment_maintenance_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("equipment_id", "performed_by"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    for field in ("maintenance_type", "description"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if not isinstance(target.performed_at, datetime):
        raise ValueError("Maintenance performed_at is required")
    if target.created_at is None:
        target.created_at = utcnow()
    for field in ("performed_at", "next_due_at", "created_at"):
        value = getattr(target, field, None)
        if value is None:
            continue
        if not isinstance(value, datetime):
            raise ValueError(f"{field} must be a datetime")
        if value.tzinfo is None or value.utcoffset() is None:
            value = value.replace(tzinfo=timezone.utc)
            setattr(target, field, value)
    now = utcnow()
    performed_at = target.performed_at.astimezone(timezone.utc)
    created_at = target.created_at.astimezone(timezone.utc)
    if performed_at > now:
        raise ValueError("Maintenance date cannot be in the future")
    if created_at > now:
        raise ValueError("Maintenance creation timestamp cannot be in the future")
    if target.next_due_at is not None and target.next_due_at.astimezone(timezone.utc) <= performed_at:
        raise ValueError("Next maintenance due date must follow the performed date")
    equipment = connection.execute(
        text("SELECT id FROM equipment WHERE id = :id"), {"id": target.equipment_id}
    ).first()
    if equipment is None:
        raise ValueError("Maintenance record requires an existing equipment item")


def _block_equipment_check_mutation(mapper, connection, target):
    raise ValueError("Equipment check records are immutable; create a new check record for corrections")


def _block_equipment_maintenance_mutation(mapper, connection, target):
    raise ValueError("Equipment maintenance records are immutable; create a new maintenance record for corrections")


def _validate_equipment_calibration_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("equipment_id", "recorded_by"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    if not isinstance(target.certificate_number, str) or not target.certificate_number.strip():
        raise ValueError("Calibration certificate_number cannot be blank")
    target.certificate_number = target.certificate_number.strip()
    if target.result not in {"pass", "fail", "limited"}:
        raise ValueError("Invalid equipment calibration result")
    for field in ("calibrated_at", "valid_until"):
        value = getattr(target, field, None)
        if not isinstance(value, datetime):
            raise ValueError(f"{field} must be a datetime")
        if value.tzinfo is None or value.utcoffset() is None:
            value = value.replace(tzinfo=timezone.utc)
            setattr(target, field, value)
    if target.calibrated_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("Calibration date cannot be in the future")
    if target.valid_until.astimezone(timezone.utc) <= target.calibrated_at.astimezone(timezone.utc):
        raise ValueError("Calibration validity must end after calibration date")
    if target.certificate_reference is not None:
        if not isinstance(target.certificate_reference, str):
            raise ValueError("certificate_reference must be text")
        target.certificate_reference = target.certificate_reference.strip() or None
    equipment = connection.execute(
        text("SELECT id FROM equipment WHERE id = :id"), {"id": target.equipment_id}
    ).first()
    if equipment is None:
        raise ValueError("Calibration record requires an existing equipment item")


def _block_equipment_calibration_mutation(mapper, connection, target):
    raise ValueError("Equipment calibration records are immutable; create a new calibration record for corrections")


def _validate_calibration_certificate_file_insert(mapper, connection, target):
    from pathlib import PurePosixPath
    from sqlalchemy import text
    for field in ("calibration_id", "uploaded_by"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    if not isinstance(target.file_name, str) or not target.file_name.strip():
        raise ValueError("Calibration certificate file_name cannot be blank")
    filename = target.file_name.strip()
    if PurePosixPath(filename).name != filename or "/" in filename or "\\\\" in filename or not filename.lower().endswith(".pdf"):
        raise ValueError("Calibration certificate must use a safe PDF filename")
    target.file_name = filename
    if target.content_type != "application/pdf":
        raise ValueError("Calibration certificate content_type must be application/pdf")
    if type(target.size_bytes) is not int or target.size_bytes <= 0:
        raise ValueError("Calibration certificate size_bytes must be a positive integer")
    if not isinstance(target.sha256, str) or len(target.sha256) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in target.sha256):
        raise ValueError("Calibration certificate SHA-256 must be a 64-character hexadecimal digest")
    target.sha256 = target.sha256.lower()
    if not isinstance(target.storage_key, str) or not target.storage_key.strip() or "/" in target.storage_key or "\\\\" in target.storage_key or target.storage_key in {".", ".."}:
        raise ValueError("Calibration certificate storage_key must be a safe single path component")
    target.uploaded_at = target.uploaded_at or utcnow()
    if not isinstance(target.uploaded_at, datetime) or target.uploaded_at.tzinfo is None or target.uploaded_at.utcoffset() is None:
        raise ValueError("uploaded_at must be a timezone-aware datetime")
    if target.uploaded_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("uploaded_at cannot be in the future")
    calibration = connection.execute(
        text("SELECT equipment_id FROM equipment_calibrations WHERE id = :id"),
        {"id": target.calibration_id},
    ).first()
    if calibration is None:
        raise ValueError("Calibration certificate file requires an existing calibration record")
    existing = connection.execute(
        text("SELECT id FROM equipment_calibration_certificate_files WHERE calibration_id = :id LIMIT 1"),
        {"id": target.calibration_id},
    ).first()
    if existing is not None:
        raise ValueError("A calibration record can have only one archived certificate file")


def _block_calibration_certificate_file_mutation(mapper, connection, target):
    raise ValueError("Archived calibration certificate files are immutable; create a new calibration record for corrections")


def _validate_equipment_usage_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("equipment_id", "task_id", "operator_user_id"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    if not isinstance(target.purpose, str) or not target.purpose.strip():
        raise ValueError("Equipment usage purpose cannot be blank")
    target.purpose = target.purpose.strip()
    if target.ended_at is not None or target.end_status is not None:
        raise ValueError("New equipment usage must start active without closure provenance")
    for field in ("started_at",):
        value = getattr(target, field, None)
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{field} must be timezone-aware")
    target.created_at = target.created_at or utcnow()
    if not isinstance(target.created_at, datetime) or target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("created_at must be timezone-aware")
    now = utcnow()
    started_at = target.started_at.astimezone(timezone.utc)
    created_at = target.created_at.astimezone(timezone.utc)
    if started_at > now:
        raise ValueError("Equipment usage start timestamp cannot be in the future")
    if created_at > now:
        raise ValueError("Equipment usage creation timestamp cannot be in the future")
    if created_at < started_at:
        raise ValueError("Equipment usage creation timestamp cannot predate its start")
    task = connection.execute(
        text("SELECT equipment_id, assigned_to, status FROM test_tasks WHERE id = :id"),
        {"id": target.task_id},
    ).mappings().first()
    if task is None or task["equipment_id"] != target.equipment_id or task["status"] not in {"planned", "in_progress"}:
        raise ValueError("Equipment usage must match a planned or starting task assigned to the equipment")
    if task["assigned_to"] is not None and task["assigned_to"] != target.operator_user_id:
        raise ValueError("Equipment usage operator must match the assigned technician")
    equipment = connection.execute(
        text("SELECT status FROM equipment WHERE id = :id"),
        {"id": target.equipment_id},
    ).mappings().first()
    if equipment is None or equipment["status"] not in {"available", "in_use"}:
        raise ValueError("Equipment usage requires equipment available for testing")
    active = connection.execute(
        text("SELECT id FROM equipment_usage_records WHERE equipment_id = :id AND ended_at IS NULL LIMIT 1"),
        {"id": target.equipment_id},
    ).first()
    if active is not None:
        raise ValueError("Equipment already has an active usage record")


def _validate_equipment_usage_closure(target):
    if target.end_status not in {"completed", "cancelled"}:
        raise ValueError("Equipment usage closure requires a valid terminal status")
    if not isinstance(target.ended_at, datetime):
        raise ValueError("Equipment usage ended_at must be a datetime")
    if not isinstance(target.started_at, datetime):
        raise ValueError("Equipment usage started_at must be a datetime")
    if (
        target.ended_at.tzinfo is None or target.ended_at.utcoffset() is None
        or target.started_at.tzinfo is None or target.started_at.utcoffset() is None
    ):
        raise ValueError("Equipment usage closure timestamps must be timezone-aware")
    ended_at = target.ended_at.astimezone(timezone.utc)
    started_at = target.started_at.astimezone(timezone.utc)
    if ended_at <= started_at:
        raise ValueError("Equipment usage end time must follow its start time")
    if ended_at > utcnow():
        raise ValueError("Equipment usage end timestamp cannot be in the future")


def _guard_equipment_usage_update(mapper, connection, target):
    state = inspect(target)
    immutable = ("equipment_id", "task_id", "operator_user_id", "started_at", "purpose", "created_at")
    if any(state.attrs[name].history.has_changes() for name in immutable):
        raise ValueError("Equipment usage identity and start evidence are immutable")
    ended_history = state.attrs.ended_at.history
    status_history = state.attrs.end_status.history
    if ended_history.has_changes() or status_history.has_changes():
        previous_end = ended_history.deleted[0] if ended_history.deleted else None
        current_end = ended_history.added[0] if ended_history.added else target.ended_at
        if previous_end is not None or current_end is None:
            raise ValueError("Equipment usage can only be closed once")
        if not ended_history.has_changes() or not status_history.has_changes():
            raise ValueError("Equipment usage closure requires both end time and terminal status")
        _validate_equipment_usage_closure(target)


def _block_equipment_usage_delete(mapper, connection, target):
    raise ValueError("Equipment usage records are controlled audit evidence and cannot be deleted")


event.listen(EquipmentUsageRecord, "before_insert", _validate_equipment_usage_insert)
event.listen(EquipmentUsageRecord, "before_update", _guard_equipment_usage_update)
event.listen(EquipmentUsageRecord, "before_delete", _block_equipment_usage_delete)


class TestTemplate(Base):
    __tablename__ = "test_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    template_code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    test_type: Mapped[str] = mapped_column(String(100), index=True)
    method_document_id: Mapped[int | None] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str | None] = mapped_column(String(40))
    parameters: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    acceptance_criteria: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TestTask(Base):
    __tablename__ = "test_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_code: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id"), index=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("test_templates.id"))
    equipment_id: Mapped[int | None] = mapped_column(ForeignKey("equipment.id"))
    external_provider_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_external_providers.id", ondelete="RESTRICT"), index=True)
    external_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    method_version: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30), default="planned", index=True)
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completion_evidence: Mapped[str | None] = mapped_column(Text)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancellation_reason: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _validate_task_lifecycle_timestamp(value, field_name):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"TestTask {field_name} must be a timezone-aware datetime")
    normalized = value.astimezone(timezone.utc)
    if normalized > utcnow():
        raise ValueError(f"TestTask {field_name} cannot be in the future")
    return normalized


def _guard_test_task_lifecycle(mapper, connection, target):
    state = inspect(target)
    immutable = (
        "task_code", "sample_id", "template_id", "equipment_id",
        "external_provider_id", "external_due_at", "method_version",
        "created_by", "created_at",
    )
    if any(state.attrs[name].history.has_changes() for name in immutable):
        raise ValueError("TestTask identity and approved execution scope are immutable")
    if state.attrs.assigned_to.history.has_changes() and target.status != "planned":
        raise ValueError("A TestTask assignee is immutable after execution starts")
    status_history = state.attrs.status.history
    if status_history.has_changes():
        previous = status_history.deleted[0] if status_history.deleted else None
        current = status_history.added[0] if status_history.added else target.status
        allowed = {
            "planned": {"in_progress", "cancelled"},
            "in_progress": {"completed", "cancelled"},
        }
        if current not in allowed.get(previous, set()):
            raise ValueError("TestTask status transition is not permitted")
        started_at = None
        if current == "in_progress" or target.started_at is not None:
            started_at = _validate_task_lifecycle_timestamp(target.started_at, "started_at")
        if current == "completed":
            if target.completed_at is None or not (target.completion_evidence or "").strip():
                raise ValueError("Completed TestTask requires start time, completion time and evidence")
            completed_at = _validate_task_lifecycle_timestamp(target.completed_at, "completed_at")
            if started_at is None or completed_at < started_at:
                raise ValueError("TestTask completion time cannot precede its start time")
        if current == "cancelled":
            if target.cancelled_at is None or len((target.cancellation_reason or "").strip()) < 10:
                raise ValueError("Cancelled TestTask requires cancellation time and a meaningful reason")
            if previous == "planned" and target.started_at is not None:
                raise ValueError("A task cancelled before execution cannot contain a start time")
            cancelled_at = _validate_task_lifecycle_timestamp(target.cancelled_at, "cancelled_at")
            if started_at is not None and cancelled_at < started_at:
                raise ValueError("TestTask cancellation time cannot precede its start time")
        if current == "completed" and (target.cancelled_at is not None or target.cancellation_reason is not None):
            raise ValueError("A completed TestTask cannot contain cancellation metadata")
        if current == "cancelled" and (target.completed_at is not None or target.completion_evidence is not None):
            raise ValueError("A cancelled TestTask cannot contain completion metadata")
        return
    protected = (
        "started_at", "completed_at", "completion_evidence", "cancelled_at", "cancellation_reason",
    )
    if target.status == "planned" and (
        any(getattr(target, name) is not None for name in protected)
        or any(state.attrs[name].history.has_changes() for name in protected)
    ):
        raise ValueError("A planned TestTask cannot contain execution or terminal evidence")
    if target.status != "planned" and any(
        state.attrs[name].history.has_changes() for name in protected
    ):
        raise ValueError("TestTask execution is immutable; terminal evidence is immutable")


event.listen(TestTask, "before_update", _guard_test_task_lifecycle)



class EquipmentCalibration(Base):
    __tablename__ = "equipment_calibrations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"), index=True)
    certificate_number: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    calibrated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    result: Mapped[str] = mapped_column(String(20))
    certificate_reference: Mapped[str | None] = mapped_column(String(500))
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)



class DocumentVersionFile(Base):
    """Immutable, server-hashed archive for one controlled document version."""
    __tablename__ = "document_version_files"
    __table_args__ = (UniqueConstraint("document_version_id", name="uq_document_version_file_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    document_version_id: Mapped[int] = mapped_column(ForeignKey("document_versions.id", ondelete="RESTRICT"), index=True)
    storage_key: Mapped[str] = mapped_column(String(80), unique=True)
    file_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(160))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _validate_document_version_file_insert(mapper, connection, target):
    if type(target.document_version_id) is not int or target.document_version_id <= 0:
        raise ValueError("Document version file requires a positive document_version_id")
    if not isinstance(target.storage_key, str) or len(target.storage_key) != 32 or any(ch not in "0123456789abcdef" for ch in target.storage_key):
        raise ValueError("Document version file storage_key must be a server-generated UUID hex key")
    if not isinstance(target.file_name, str) or not target.file_name.strip() or len(target.file_name) > 255:
        raise ValueError("Document version file name is invalid")
    if target.content_type != "application/pdf":
        raise ValueError("Controlled document archive must be a PDF")
    if type(target.size_bytes) is not int or target.size_bytes <= 0:
        raise ValueError("Document version file size must be positive")
    if not isinstance(target.sha256, str) or len(target.sha256) != 64 or any(ch not in "0123456789abcdef" for ch in target.sha256):
        raise ValueError("Document version file SHA-256 must be lowercase hexadecimal")
    if type(target.uploaded_by) is not int or target.uploaded_by <= 0:
        raise ValueError("Document version file uploader must be a positive integer")


def _block_document_version_file_mutation(mapper, connection, target):
    raise ValueError("Controlled document version file archives are immutable")


class EquipmentCalibrationCertificateFile(Base):
    """Immutable, server-hashed PDF certificate attached to one calibration record."""
    __tablename__ = "equipment_calibration_certificate_files"
    __table_args__ = (UniqueConstraint("calibration_id", name="uq_equipment_calibration_certificate_file"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    calibration_id: Mapped[int] = mapped_column(ForeignKey("equipment_calibrations.id", ondelete="RESTRICT"), index=True)
    storage_key: Mapped[str] = mapped_column(String(80), unique=True)
    file_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(160))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EquipmentCheck(Base):
    __tablename__ = "equipment_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"), index=True)
    check_type: Mapped[str] = mapped_column(String(60))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    result: Mapped[str] = mapped_column(String(20))
    observations: Mapped[str] = mapped_column(Text)
    performed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class EquipmentMaintenance(Base):
    __tablename__ = "equipment_maintenance"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"), index=True)
    maintenance_type: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(Text)
    performed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    performed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SampleReceiptInspection(Base):
    __tablename__ = "sample_receipt_inspections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id"), index=True)
    quantity_received: Mapped[int] = mapped_column(Integer)
    packaging_condition: Mapped[str] = mapped_column(String(30))
    seal_condition: Mapped[str | None] = mapped_column(String(30))
    identification_match: Mapped[bool] = mapped_column(Boolean)
    decision: Mapped[str] = mapped_column(String(30), index=True)
    condition_notes: Mapped[str | None] = mapped_column(Text)
    discrepancy_notes: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SampleCustodyTransfer(Base):
    __tablename__ = "sample_custody_transfers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id"), index=True)
    from_location: Mapped[str] = mapped_column(String(200))
    to_location: Mapped[str] = mapped_column(String(200))
    sender_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    recipient_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    dispatch_condition: Mapped[str] = mapped_column(Text)
    received_condition: Mapped[str | None] = mapped_column(Text)
    decision_notes: Mapped[str | None] = mapped_column(Text)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SampleAliquot(Base):
    __tablename__ = "sample_aliquots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id", ondelete="RESTRICT"), index=True)
    aliquot_code: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    unit: Mapped[str] = mapped_column(String(20), default="pcs")
    purpose: Mapped[str] = mapped_column(String(240))
    preparation_method_document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id", ondelete="RESTRICT"))
    preparation_method_version: Mapped[str] = mapped_column(String(40))
    preparation_condition: Mapped[str] = mapped_column(Text)
    storage_location: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    prepared_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    prepared_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SampleRetentionPlan(Base):
    __tablename__ = "sample_retention_plans"
    __table_args__ = (
        # NULL aliquot_id represents the whole sample; coalesce makes it a
        # real uniqueness key instead of relying on NULL-distinct semantics.
        Index(
            "uq_sample_retention_plan_target_revision",
            "sample_id",
            func.coalesce(column("aliquot_id"), 0),
            "revision",
            unique=True,
        ),
        Index(
            "uq_sample_retention_plan_active_target",
            "sample_id",
            func.coalesce(column("aliquot_id"), 0),
            unique=True,
            sqlite_where=text("status IN ('active', 'release_requested')"),
            postgresql_where=text("status IN ('active', 'release_requested')"),
        ),
        Index(
            "uq_sample_retention_plan_draft_target",
            "sample_id",
            func.coalesce(column("aliquot_id"), 0),
            unique=True,
            sqlite_where=text("status = 'draft'"),
            postgresql_where=text("status = 'draft'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id", ondelete="RESTRICT"), index=True)
    aliquot_id: Mapped[int | None] = mapped_column(ForeignKey("sample_aliquots.id", ondelete="RESTRICT"), index=True)
    revision: Mapped[int] = mapped_column(Integer)
    retention_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    storage_location: Mapped[str] = mapped_column(String(200))
    storage_conditions: Mapped[str] = mapped_column(Text)
    responsible_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    change_reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    release_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_request_reason: Mapped[str | None] = mapped_column(Text)
    release_request_evidence: Mapped[str | None] = mapped_column(String(1000))
    released_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_approval_evidence: Mapped[str | None] = mapped_column(String(1000))


class SampleDisposition(Base):
    __tablename__ = "sample_dispositions"
    __table_args__ = (
        # Only one pending/approved disposition may exist for a whole sample
        # or a specific aliquot. Completed/rejected history remains unlimited.
        Index(
            "uq_sample_disposition_open_target",
            "sample_id",
            func.coalesce(column("aliquot_id"), 0),
            unique=True,
            sqlite_where=text("status IN ('requested', 'approved')"),
            postgresql_where=text("status IN ('requested', 'approved')"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id", ondelete="RESTRICT"), index=True)
    aliquot_id: Mapped[int | None] = mapped_column(ForeignKey("sample_aliquots.id", ondelete="RESTRICT"), index=True)
    action: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str] = mapped_column(Text)
    customer_authorization_reference: Mapped[str] = mapped_column(String(500))
    disposition_method: Mapped[str | None] = mapped_column(String(500))
    customer_recipient_name: Mapped[str | None] = mapped_column(String(200))
    witness_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(30), default="requested", index=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completion_evidence: Mapped[str | None] = mapped_column(String(1000))
    rejected_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rejection_reason: Mapped[str | None] = mapped_column(Text)


class EquipmentCalibrationImpactAssessment(Base):
    """Auditable technical assessment of results potentially affected by calibration."""
    __tablename__ = "equipment_calibration_impact_assessments"
    # A single adverse calibration event has one controlled impact assessment.
    # Enforce this at the database layer as well as in the API workflow.
    __table_args__ = (
        UniqueConstraint("calibration_id", name="uq_calibration_impact_assessment_calibration"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id", ondelete="RESTRICT"), index=True)
    calibration_id: Mapped[int] = mapped_column(ForeignKey("equipment_calibrations.id", ondelete="RESTRICT"), index=True)
    candidate_test_record_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    candidate_ic_electrical_measurement_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    candidate_ic_package_inspection_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    candidate_ic_reliability_study_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    affected_ic_reliability_report_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    candidate_usage_record_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    candidate_task_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    candidate_reliability_study_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    affected_report_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    affected_reliability_report_ids: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    assessment_rationale: Mapped[str] = mapped_column(Text)
    evidence_reference: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    disposition: Mapped[str | None] = mapped_column(String(30))
    review_notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EquipmentCalibrationReportRestriction(Base):
    """Controlled restriction on use of a customer report after calibration impact review."""
    __tablename__ = "equipment_calibration_report_restrictions"
    __table_args__ = (
        UniqueConstraint("report_action_id", name="uq_calibration_report_restriction_action"),
        Index("ix_cal_report_restriction_report_status", "report_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_action_id: Mapped[int] = mapped_column(ForeignKey("equipment_calibration_impact_report_actions.id", ondelete="RESTRICT"), index=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), index=True)
    restriction_scope: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_notes: Mapped[str | None] = mapped_column(Text)
    released_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(Text)
    release_evidence: Mapped[str | None] = mapped_column(String(1000))


class EquipmentCalibrationReportRestrictionNotice(Base):
    """Evidence of customer notification and acknowledgement for a report restriction."""
    __tablename__ = "equipment_calibration_report_restriction_notices"
    __table_args__ = (
        UniqueConstraint(
            "restriction_id", "original_delivery_id",
            name="uq_cal_restriction_notice_delivery",
        ),
        Index("ix_cal_report_restriction_notice_restriction", "restriction_id", "sent_at"),
        Index("ix_cal_report_restriction_notice_restriction_id", "restriction_id"),
        Index("ix_cal_report_restriction_notice_delivery_id", "original_delivery_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    restriction_id: Mapped[int] = mapped_column(
        ForeignKey("equipment_calibration_report_restrictions.id", ondelete="RESTRICT")
    )
    original_delivery_id: Mapped[int] = mapped_column(
        ForeignKey("laboratory_optocoupler_report_deliveries.id", ondelete="RESTRICT")
    )
    channel: Mapped[str] = mapped_column(String(20))
    recipient_name: Mapped[str] = mapped_column(String(200))
    recipient_email: Mapped[str | None] = mapped_column(String(320))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    evidence_reference: Mapped[str] = mapped_column(String(1000))
    notes: Mapped[str | None] = mapped_column(String(2000))
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledged_by_name: Mapped[str | None] = mapped_column(String(200))
    acknowledgement_reference: Mapped[str | None] = mapped_column(String(1000))
    acknowledgement_recorded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class EquipmentCalibrationImpactNonconformity(Base):
    """Traceable link between a calibration impact assessment and an NCR."""
    __tablename__ = "equipment_calibration_impact_nonconformities"
    __table_args__ = (
        UniqueConstraint("assessment_id", "nonconformity_id", name="uq_calibration_impact_nc"),
        Index("ix_cal_impact_nc_assessment", "assessment_id"),
        Index("ix_cal_impact_nc_ncid", "nonconformity_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[int] = mapped_column(
        ForeignKey("equipment_calibration_impact_assessments.id", ondelete="RESTRICT")
    )
    nonconformity_id: Mapped[int] = mapped_column(
        ForeignKey("nonconformities.id", ondelete="RESTRICT")
    )
    linkage_reason: Mapped[str] = mapped_column(Text)
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EquipmentCalibrationImpactReportAction(Base):
    """Controlled, report-by-report disposition resulting from calibration impact review."""
    __tablename__ = "equipment_calibration_impact_report_actions"
    __table_args__ = (
        UniqueConstraint("assessment_id", "report_id", name="uq_cal_impact_report_action"),
        Index("ix_cal_impact_report_assessment", "assessment_id"),
        Index("ix_cal_impact_report_report", "report_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[int] = mapped_column(
        ForeignKey("equipment_calibration_impact_assessments.id", ondelete="RESTRICT")
    )
    report_id: Mapped[int] = mapped_column(
        ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT")
    )
    action_type: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(20), default="planned", index=True)
    rationale: Mapped[str] = mapped_column(Text)
    evidence_reference: Mapped[str | None] = mapped_column(String(1000))
    replacement_report_id: Mapped[int | None] = mapped_column(
        ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT")
    )
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def _guard_sample_workflow_transition(target, *, transition_fields, label):
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    status_history = state.attrs.status.history
    if not status_history.has_changes():
        raise ValueError(f"{label} controlled history fields can only change as part of a valid status transition")
    old_status = status_history.deleted[0] if status_history.deleted else None
    transition = (old_status, target.status)
    permitted = transition_fields.get(transition)
    if permitted is None:
        raise ValueError(
            f"{label} has an invalid status transition: {old_status!r} -> {target.status!r}"
        )
    forbidden = changed - permitted
    if forbidden:
        raise ValueError(
            f"{label} is controlled history; this transition cannot change: "
            + ", ".join(sorted(forbidden))
        )


def _validate_sample_aliquot_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("sample_id", "prepared_by", "preparation_method_document_id"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    if not isinstance(target.aliquot_code, str) or not target.aliquot_code.strip():
        raise ValueError("aliquot_code cannot be blank")
    target.aliquot_code = target.aliquot_code.strip()
    for field in ("unit", "purpose", "preparation_method_version", "preparation_condition", "storage_location"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if type(target.quantity) is not int or target.quantity <= 0:
        raise ValueError("Aliquot quantity must be a positive integer")
    target.status = target.status or "draft"
    if target.status != "draft" or target.approved_by is not None or target.approved_at is not None:
        raise ValueError("New sample aliquot must start as an unapproved draft")
    target.prepared_at = target.prepared_at or utcnow()
    if target.prepared_at.tzinfo is None or target.prepared_at.utcoffset() is None:
        raise ValueError("prepared_at must be timezone-aware")
    sample = connection.execute(
        text("SELECT quantity, receipt_status, status FROM samples WHERE id = :id"),
        {"id": target.sample_id},
    ).mappings().first()
    if sample is None or sample["receipt_status"] != "accepted" or sample["status"] in {"rejected", "quarantined", "destroyed", "returned"}:
        raise ValueError("Aliquot preparation requires an accepted sample in laboratory custody")
    allocated = connection.execute(
        text("SELECT COALESCE(SUM(quantity), 0) AS allocated FROM sample_aliquots WHERE sample_id = :id"),
        {"id": target.sample_id},
    ).mappings().first()
    if allocated is not None and allocated["allocated"] + target.quantity > sample["quantity"]:
        raise ValueError("Aliquot quantity exceeds the remaining declared sample quantity")
    method = connection.execute(
        text("SELECT d.status, d.current_version, v.status AS version_status, v.created_by, v.approved_by, v.approved_at FROM controlled_documents d JOIN document_versions v ON v.document_id = d.id AND v.version = :version WHERE d.id = :document_id"),
        {"document_id": target.preparation_method_document_id, "version": target.preparation_method_version},
    ).mappings().first()
    if (
        method is None or method["status"] != "active"
        or method["current_version"] != target.preparation_method_version
        or method["version_status"] != "approved"
        or method["approved_by"] is None or method["approved_at"] is None
        or method["approved_by"] == method["created_by"]
    ):
        raise ValueError("Aliquot preparation requires a current independently approved controlled method")
    pending_transfer = connection.execute(
        text("SELECT id FROM sample_custody_transfers WHERE sample_id = :id AND status = 'pending' LIMIT 1"),
        {"id": target.sample_id},
    ).first()
    if pending_transfer is not None:
        raise ValueError("Cannot prepare aliquots during a pending custody transfer")
    reservation = connection.execute(
        text("SELECT id FROM sample_retention_plans WHERE sample_id = :id AND aliquot_id IS NULL AND status IN ('active', 'release_requested') UNION ALL SELECT id FROM sample_dispositions WHERE sample_id = :id AND aliquot_id IS NULL AND status IN ('requested', 'approved') LIMIT 1"),
        {"id": target.sample_id},
    ).first()
    if reservation is not None:
        raise ValueError("Cannot prepare aliquots while the whole sample has an active lifecycle reservation")
    open_task = connection.execute(
        text("SELECT id FROM test_tasks WHERE sample_id = :id AND status NOT IN ('completed', 'cancelled') LIMIT 1"),
        {"id": target.sample_id},
    ).first()
    if open_task is not None:
        raise ValueError("Cannot prepare aliquots while the sample has an open test task")


def _guard_sample_aliquot_update(mapper, connection, target):
    state = inspect(target)
    status_history = state.attrs.status.history
    previous_status = status_history.deleted[0] if status_history.deleted else None
    if previous_status == "draft" and target.status == "available":
        approved_at = target.approved_at
        if (
            type(target.approved_by) is not int
            or target.approved_by <= 0
            or target.approved_by == target.prepared_by
            or not isinstance(approved_at, datetime)
            or approved_at.tzinfo is None
            or approved_at.utcoffset() is None
            or approved_at.astimezone(timezone.utc) > utcnow()
        ):
            raise ValueError("Sample aliquot approval requires an independent positive approver and non-future timezone-aware approval time")
    _guard_sample_workflow_transition(
        target,
        transition_fields={
            ("draft", "available"): {"status", "approved_by", "approved_at"},
            ("available", "returned"): {"status"},
            ("available", "disposed"): {"status"},
        },
        label="SampleAliquot",
    )


def _validate_sample_retention_plan_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("sample_id", "responsible_user_id", "created_by"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    if target.aliquot_id is not None and (type(target.aliquot_id) is not int or target.aliquot_id <= 0):
        raise ValueError("aliquot_id must be a positive integer")
    if type(target.revision) is not int or target.revision <= 0:
        raise ValueError("Retention plan revision must be a positive integer")
    for field in ("storage_location", "storage_conditions", "change_reason"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if len(target.change_reason) < 5:
        raise ValueError("Retention plan change_reason must be substantive")
    target.status = target.status or "draft"
    if target.status != "draft":
        raise ValueError("New retention plan must start as a draft")
    if any(getattr(target, field, None) is not None for field in (
        "approved_by", "approved_at", "release_requested_by", "release_requested_at",
        "release_request_reason", "release_request_evidence", "released_by",
        "released_at", "release_approval_evidence",
    )):
        raise ValueError("New retention plan cannot contain approval or release provenance")
    target.created_at = target.created_at or utcnow()
    for field in ("created_at", "retention_until"):
        value = getattr(target, field, None)
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"{field} must be timezone-aware")
    if target.retention_until.astimezone(timezone.utc) <= target.created_at.astimezone(timezone.utc):
        raise ValueError("retention_until must be later than plan creation")
    sample = connection.execute(
        text("SELECT receipt_status, status FROM samples WHERE id = :id"),
        {"id": target.sample_id},
    ).mappings().first()
    if sample is None or sample["receipt_status"] != "accepted" or sample["status"] in {"rejected", "quarantined", "destroyed", "returned"}:
        raise ValueError("Retention plan requires an accepted sample in laboratory custody")
    if target.aliquot_id is not None:
        aliquot = connection.execute(
            text("SELECT sample_id, status FROM sample_aliquots WHERE id = :id"),
            {"id": target.aliquot_id},
        ).mappings().first()
        if aliquot is None or aliquot["sample_id"] != target.sample_id or aliquot["status"] != "available":
            raise ValueError("Retention plan aliquot must belong to the sample and remain available")
    revisions = connection.execute(
        text("SELECT COALESCE(MAX(revision), 0) AS max_revision, SUM(CASE WHEN status = 'draft' THEN 1 ELSE 0 END) AS draft_count, SUM(CASE WHEN status = 'release_requested' THEN 1 ELSE 0 END) AS pending_release_count FROM sample_retention_plans WHERE sample_id = :sample_id AND ((aliquot_id IS NULL AND :aliquot_id IS NULL) OR aliquot_id = :aliquot_id)"),
        {"sample_id": target.sample_id, "aliquot_id": target.aliquot_id},
    ).mappings().first()
    if revisions is not None:
        if (revisions["draft_count"] or 0) > 0 or (revisions["pending_release_count"] or 0) > 0:
            raise ValueError("Retention plan cannot be revised while draft or release review is pending")
        if target.revision != revisions["max_revision"] + 1:
            raise ValueError("Retention plan revision must be the next sequential revision")
    elif target.revision != 1:
        raise ValueError("Initial retention plan revision must be 1")


def _guard_sample_retention_plan_update(mapper, connection, target):
    state = inspect(target)
    status_history = state.attrs.status.history
    previous_status = status_history.deleted[0] if status_history.deleted else None
    positive = lambda value: type(value) is int and value > 0
    if previous_status == "draft" and target.status == "active":
        approved_at = target.approved_at
        if (
            not positive(target.approved_by)
            or target.approved_by == target.created_by
            or approved_at is None
            or approved_at.tzinfo is None
            or approved_at.utcoffset() is None
        ):
            raise ValueError("Retention plan approval requires an independent approver and timezone-aware approval time")
    if previous_status == "active" and target.status == "release_requested":
        requested_at = target.release_requested_at
        if (
            not positive(target.release_requested_by)
            or target.release_requested_by in {target.created_by, target.approved_by}
            or requested_at is None
            or requested_at.tzinfo is None
            or requested_at.utcoffset() is None
            or not isinstance(target.release_request_reason, str)
            or not target.release_request_reason.strip()
            or not isinstance(target.release_request_evidence, str)
            or not target.release_request_evidence.strip()
        ):
            raise ValueError("Retention release request requires an independent requester, timezone-aware time, reason, and evidence")
        target.release_request_reason = target.release_request_reason.strip()
        target.release_request_evidence = target.release_request_evidence.strip()
    if previous_status == "release_requested" and target.status == "released":
        released_at = target.released_at
        if (
            not positive(target.released_by)
            or target.released_by in {target.created_by, target.approved_by, target.release_requested_by}
            or released_at is None
            or released_at.tzinfo is None
            or released_at.utcoffset() is None
            or not isinstance(target.release_approval_evidence, str)
            or not target.release_approval_evidence.strip()
        ):
            raise ValueError("Retention release approval requires an independent approver, timezone-aware time, and evidence")
        target.release_approval_evidence = target.release_approval_evidence.strip()
    _guard_sample_workflow_transition(
        target,
        transition_fields={
            ("draft", "active"): {"status", "approved_by", "approved_at"},
            ("active", "superseded"): {"status"},
            ("active", "release_requested"): {
                "status", "release_requested_by", "release_requested_at",
                "release_request_reason", "release_request_evidence",
            },
            ("release_requested", "released"): {
                "status", "released_by", "released_at", "release_approval_evidence",
            },
            ("release_requested", "active"): {"status"},
        },
        label="SampleRetentionPlan",
    )


def _validate_sample_disposition_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("sample_id", "requested_by"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    if target.aliquot_id is not None and (type(target.aliquot_id) is not int or target.aliquot_id <= 0):
        raise ValueError("aliquot_id must be a positive integer")
    if target.witness_user_id is not None and (type(target.witness_user_id) is not int or target.witness_user_id <= 0):
        raise ValueError("witness_user_id must be a positive integer")
    if target.action not in {"return_to_customer", "destroy"}:
        raise ValueError("Unsupported sample disposition action")
    for field in ("reason", "customer_authorization_reference"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if target.action == "return_to_customer":
        if not isinstance(target.customer_recipient_name, str) or not target.customer_recipient_name.strip():
            raise ValueError("Customer recipient name is required for sample return")
        target.customer_recipient_name = target.customer_recipient_name.strip()
    if target.action == "destroy":
        if not isinstance(target.disposition_method, str) or not target.disposition_method.strip():
            raise ValueError("Controlled destruction method is required")
        if target.witness_user_id is None or target.witness_user_id == target.requested_by:
            raise ValueError("Sample destruction requires an independent witness")
        target.disposition_method = target.disposition_method.strip()
    target.status = target.status or "requested"
    if target.status != "requested" or any(getattr(target, field, None) is not None for field in (
        "approved_by", "approved_at", "completed_by", "completed_at",
        "completion_evidence", "rejected_by", "rejected_at", "rejection_reason",
    )):
        raise ValueError("New sample disposition must start requested without approval or completion provenance")
    target.requested_at = target.requested_at or utcnow()
    if target.requested_at.tzinfo is None or target.requested_at.utcoffset() is None:
        raise ValueError("requested_at must be timezone-aware")
    sample = connection.execute(
        text("SELECT receipt_status, status FROM samples WHERE id = :id"),
        {"id": target.sample_id},
    ).mappings().first()
    if sample is None or sample["receipt_status"] != "accepted" or sample["status"] in {"rejected", "quarantined", "destroyed", "returned"}:
        raise ValueError("Sample disposition requires an accepted sample still in laboratory custody")
    if target.aliquot_id is not None:
        aliquot = connection.execute(
            text("SELECT sample_id, status FROM sample_aliquots WHERE id = :id"),
            {"id": target.aliquot_id},
        ).mappings().first()
        if aliquot is None or aliquot["sample_id"] != target.sample_id or aliquot["status"] != "available":
            raise ValueError("Disposition aliquot must belong to the sample and remain available")
    reservation = connection.execute(
        text("SELECT id FROM sample_retention_plans WHERE sample_id = :sample_id AND ((aliquot_id IS NULL AND :aliquot_id IS NULL) OR aliquot_id = :aliquot_id) AND status IN ('active', 'release_requested') LIMIT 1"),
        {"sample_id": target.sample_id, "aliquot_id": target.aliquot_id},
    ).first()
    if reservation is not None:
        raise ValueError("Sample disposition cannot proceed while an active retention plan reserves the target")
    if target.witness_user_id is not None:
        witness = connection.execute(
            text("SELECT is_active FROM users WHERE id = :id"), {"id": target.witness_user_id}
        ).mappings().first()
        if witness is None or not witness["is_active"] or target.witness_user_id == target.requested_by:
            raise ValueError("Disposition witness must be another active laboratory user")
    open_task = connection.execute(
        text("SELECT id FROM test_tasks WHERE sample_id = :id AND status IN ('planned', 'in_progress') LIMIT 1"),
        {"id": target.sample_id},
    ).first()
    if open_task is not None:
        raise ValueError("Sample disposition cannot proceed while an open test task exists")
    if target.aliquot_id is None:
        open_aliquot = connection.execute(
            text("SELECT id FROM sample_aliquots WHERE sample_id = :id AND status NOT IN ('returned', 'disposed') LIMIT 1"),
            {"id": target.sample_id},
        ).first()
        if open_aliquot is not None:
            raise ValueError("All prepared aliquots must be separately disposed before whole-sample disposition")
    existing = connection.execute(
        text("SELECT id FROM sample_dispositions WHERE sample_id = :sample_id AND ((aliquot_id IS NULL AND :aliquot_id IS NULL) OR aliquot_id = :aliquot_id) AND status IN ('requested', 'approved') LIMIT 1"),
        {"sample_id": target.sample_id, "aliquot_id": target.aliquot_id},
    ).first()
    if existing is not None:
        raise ValueError("A sample disposition request is already open for this target")


def _guard_sample_disposition_update(mapper, connection, target):
    state = inspect(target)
    status_history = state.attrs.status.history
    previous_status = status_history.deleted[0] if status_history.deleted else None
    if previous_status == "approved" and target.status == "completed":
        positive = lambda value: type(value) is int and value > 0
        completed_at = target.completed_at
        if (
            not positive(target.completed_by)
            or target.completed_by in {target.requested_by, target.approved_by}
            or completed_at is None
            or completed_at.tzinfo is None
            or completed_at.utcoffset() is None
            or not isinstance(target.completion_evidence, str)
            or not target.completion_evidence.strip()
        ):
            raise ValueError("Sample disposition completion requires an independent actor, timezone-aware time, and evidence")
        if target.action == "destroy" and (
            not positive(target.witness_user_id)
            or target.witness_user_id in {target.requested_by, target.approved_by, target.completed_by}
        ):
            raise ValueError("Sample destruction witness must be independent of requester, approver, and completer")
        target.completion_evidence = target.completion_evidence.strip()
    _guard_sample_workflow_transition(
        target,
        transition_fields={
            ("requested", "approved"): {"status", "approved_by", "approved_at"},
            ("approved", "completed"): {
                "status", "completed_by", "completed_at", "completion_evidence",
            },
            ("requested", "rejected"): {
                "status", "rejected_by", "rejected_at", "rejection_reason",
            },
        },
        label="SampleDisposition",
    )


def _validate_calibration_impact_assessment_insert(mapper, connection, target):
    """Validate immutable impact snapshots and calibration provenance at creation."""
    positive = lambda value: type(value) is int and value > 0
    snapshot_fields = (
        "candidate_test_record_ids", "candidate_ic_electrical_measurement_ids",
        "candidate_ic_package_inspection_ids", "candidate_ic_reliability_study_ids",
        "affected_ic_reliability_report_ids", "candidate_usage_record_ids",
        "candidate_task_ids", "candidate_reliability_study_ids",
        "affected_report_ids", "affected_reliability_report_ids",
    )
    for field in snapshot_fields:
        values = getattr(target, field, None)
        if (
            not isinstance(values, list)
            or any(not positive(value) for value in values)
            or len(values) != len(set(values))
        ):
            raise ValueError(f"Calibration impact assessment {field} must be a unique list of positive integer identifiers")
    if (
        not positive(target.equipment_id)
        or not positive(target.calibration_id)
        or not positive(target.created_by)
        or target.status not in (None, "pending")
        or target.reviewed_by is not None
        or target.reviewed_at is not None
        or target.disposition is not None
        or target.review_notes is not None
        or not isinstance(target.assessment_rationale, str)
        or not target.assessment_rationale.strip()
        or not isinstance(target.evidence_reference, str)
        or not target.evidence_reference.strip()
    ):
        raise ValueError("Calibration impact assessment must begin as a complete pending snapshot without review fields")
    if connection is None:
        raise ValueError("Calibration impact assessment requires calibration source validation")
    source = connection.execute(
        text("""
            SELECT equipment_id, result
            FROM equipment_calibrations
            WHERE id = :calibration_id
        """),
        {"calibration_id": target.calibration_id},
    ).first()
    if source is None:
        raise ValueError("Calibration impact assessment source calibration does not exist")
    values = source._mapping if hasattr(source, "_mapping") else source
    if values["equipment_id"] != target.equipment_id or values["result"] == "pass":
        raise ValueError("Calibration impact assessment must reference an adverse calibration for the same equipment")


def _validate_calibration_impact_report_action_insert(mapper, connection, target):
    """Only create report actions that match an approved assessment snapshot."""
    positive = lambda value: type(value) is int and value > 0
    if (
        not positive(target.assessment_id)
        or not positive(target.report_id)
        or not positive(target.created_by)
        or target.status not in (None, "planned")
        or target.completed_by is not None
        or target.completed_at is not None
        or target.replacement_report_id is not None
        or target.evidence_reference is not None
        or not isinstance(target.rationale, str)
        or not target.rationale.strip()
    ):
        raise ValueError("Calibration report action must begin as a complete planned action without completion fields")
    if connection is None:
        raise ValueError("Calibration report action requires assessment and report provenance validation")
    row = connection.execute(
        text("""
            SELECT assessment.status, assessment.disposition,
                   assessment.affected_report_ids, report.status AS report_status
            FROM equipment_calibration_impact_assessments assessment
            JOIN laboratory_optocoupler_reports report
              ON report.id = :report_id
            WHERE assessment.id = :assessment_id
        """),
        {"assessment_id": target.assessment_id, "report_id": target.report_id},
    ).first()
    if row is None:
        raise ValueError("Calibration report action assessment or report does not exist")
    values = row._mapping if hasattr(row, "_mapping") else row
    expected = {
        "no_impact": "no_action",
        "retest_required": "retest",
        "report_restriction": "restrict",
        "report_revision": "revise",
        "report_withdrawal": "withdraw",
    }.get(values["disposition"])
    candidates = values["affected_report_ids"]
    if (
        values["status"] != "reviewed"
        or expected is None
        or target.action_type != expected
        or not isinstance(candidates, list)
        or target.report_id not in candidates
        or values["report_status"] not in {"approved", "superseded"}
    ):
        raise ValueError("Calibration report action must match a reviewed disposition and an issued report in its frozen affected-report snapshot")


def _guard_calibration_impact_assessment_update(mapper, connection, target):
    _guard_sample_workflow_transition(
        target,
        transition_fields={
            ("pending", "reviewed"): {
                "status", "disposition", "review_notes", "reviewed_by", "reviewed_at",
            },
        },
        label="EquipmentCalibrationImpactAssessment",
    )
    if (
        isinstance(target.reviewed_by, bool)
        or not isinstance(target.reviewed_by, int)
        or target.reviewed_by <= 0
        or target.reviewed_by == target.created_by
    ):
        raise ValueError("Calibration impact assessment requires a positive independent reviewer")
    if (
        target.reviewed_at is None
        or target.reviewed_at.tzinfo is None
        or target.reviewed_at.utcoffset() is None
    ):
        raise ValueError("Calibration impact assessment review requires a timezone-aware timestamp")
    if target.disposition not in {
        "no_impact", "retest_required", "report_restriction",
        "report_revision", "report_withdrawal",
    }:
        raise ValueError("Calibration impact assessment requires a valid disposition")
    if not isinstance(target.review_notes, str) or not target.review_notes.strip():
        raise ValueError("Calibration impact assessment review requires meaningful notes")


def _guard_calibration_impact_report_action_update(mapper, connection, target):
    _guard_sample_workflow_transition(
        target,
        transition_fields={
            ("planned", "completed"): {
                "status", "evidence_reference", "replacement_report_id",
                "completed_by", "completed_at",
            },
        },
        label="EquipmentCalibrationImpactReportAction",
    )
    if (
        isinstance(target.completed_by, bool)
        or not isinstance(target.completed_by, int)
        or target.completed_by <= 0
        or target.completed_by == target.created_by
    ):
        raise ValueError("Calibration report action completion requires an independent positive actor")
    if (
        target.completed_at is None
        or target.completed_at.tzinfo is None
        or target.completed_at.utcoffset() is None
    ):
        raise ValueError("Calibration report action completion requires a timezone-aware timestamp")
    if not isinstance(target.evidence_reference, str) or not target.evidence_reference.strip():
        raise ValueError("Calibration report action completion requires evidence")
    if target.action_type == "revise" and target.replacement_report_id is None:
        raise ValueError("Calibration report revision completion requires a replacement report")
    if target.action_type != "revise" and target.replacement_report_id is not None:
        raise ValueError("Only a revision action may reference a replacement report")
    if target.replacement_report_id is not None and (
        isinstance(target.replacement_report_id, bool)
        or not isinstance(target.replacement_report_id, int)
        or target.replacement_report_id <= 0
    ):
        raise ValueError("Calibration report action replacement report identifier is invalid")


def _guard_calibration_report_restriction_update(mapper, connection, target):
    _guard_sample_workflow_transition(
        target,
        transition_fields={
            ("pending", "active"): {"status", "approved_by", "approved_at", "approval_notes"},
            ("active", "released"): {
                "status", "released_by", "released_at", "release_reason", "release_evidence",
            },
        },
        label="EquipmentCalibrationReportRestriction",
    )
    state = inspect(target)
    status_history = state.attrs.status.history
    old_status = status_history.deleted[0] if status_history.deleted else None
    if old_status == "pending" and target.status == "active":
        if (
            isinstance(target.approved_by, bool)
            or not isinstance(target.approved_by, int)
            or target.approved_by <= 0
            or target.approved_by == target.created_by
            or target.approved_at is None
            or target.approved_at.tzinfo is None
            or target.approved_at.utcoffset() is None
            or not isinstance(target.approval_notes, str)
            or not target.approval_notes.strip()
        ):
            raise ValueError("Calibration report restriction approval requires independent reviewer, notes, and timezone-aware time")
    elif old_status == "active" and target.status == "released":
        if (
            isinstance(target.released_by, bool)
            or not isinstance(target.released_by, int)
            or target.released_by <= 0
            or target.released_by in {target.created_by, target.approved_by}
            or target.released_at is None
            or target.released_at.tzinfo is None
            or target.released_at.utcoffset() is None
            or not isinstance(target.release_reason, str)
            or not target.release_reason.strip()
            or not isinstance(target.release_evidence, str)
            or not target.release_evidence.strip()
        ):
            raise ValueError("Calibration report restriction release requires an independent actor, evidence, and timezone-aware time")


def _guard_calibration_restriction_notice_acknowledgement(mapper, connection, target):
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    allowed = {
        "acknowledged_at", "acknowledged_by_name",
        "acknowledgement_reference", "acknowledgement_recorded_by",
    }
    if not changed or changed - allowed:
        raise ValueError("Calibration restriction notice is immutable except for its one-time acknowledgement")
    for field in allowed:
        history = state.attrs[field].history
        if history.has_changes() and history.deleted and history.deleted[0] is not None:
            raise ValueError("Calibration restriction notice acknowledgement cannot be overwritten")
    if any(getattr(target, field) is None for field in allowed):
        raise ValueError("Calibration restriction notice acknowledgement must be recorded as a complete set")
    if (
        target.acknowledged_at.tzinfo is None
        or target.acknowledged_at.utcoffset() is None
        or target.sent_at is None
        or target.sent_at.tzinfo is None
        or target.sent_at.utcoffset() is None
    ):
        raise ValueError("Calibration restriction acknowledgement and notice delivery require timezone-aware timestamps")
    if target.acknowledged_at < target.sent_at:
        raise ValueError("Calibration restriction acknowledgement cannot predate notice delivery")
    if (
        not isinstance(target.acknowledged_by_name, str)
        or not target.acknowledged_by_name.strip()
        or not isinstance(target.acknowledgement_reference, str)
        or not target.acknowledgement_reference.strip()
    ):
        raise ValueError("Calibration restriction acknowledgement requires a named contact and evidence reference")
    if (
        isinstance(target.acknowledgement_recorded_by, bool)
        or not isinstance(target.acknowledgement_recorded_by, int)
        or target.acknowledgement_recorded_by <= 0
    ):
        raise ValueError("Calibration restriction acknowledgement requires a valid recording actor")


def _block_calibration_impact_link_mutation(mapper, connection, target):
    raise ValueError("Equipment calibration impact linkage is append-only and cannot be updated")


def _block_sample_workflow_delete(mapper, connection, target):
    raise ValueError(f"{type(target).__name__} is controlled history and cannot be deleted")


event.listen(EquipmentCalibrationImpactAssessment, "before_insert", _validate_calibration_impact_assessment_insert)
event.listen(EquipmentCalibrationImpactReportAction, "before_insert", _validate_calibration_impact_report_action_insert)


for _sample_workflow_model, _sample_workflow_guard in (
    (SampleAliquot, _guard_sample_aliquot_update),
    (SampleRetentionPlan, _guard_sample_retention_plan_update),
    (SampleDisposition, _guard_sample_disposition_update),
    (EquipmentCalibrationImpactAssessment, _guard_calibration_impact_assessment_update),
    (EquipmentCalibrationImpactReportAction, _guard_calibration_impact_report_action_update),
    (EquipmentCalibrationReportRestriction, _guard_calibration_report_restriction_update),
):
    event.listen(_sample_workflow_model, "before_update", _sample_workflow_guard)
    event.listen(_sample_workflow_model, "before_delete", _block_sample_workflow_delete)


event.listen(
    EquipmentCalibrationReportRestrictionNotice,
    "before_update",
    _guard_calibration_restriction_notice_acknowledgement,
)
event.listen(
    EquipmentCalibrationReportRestrictionNotice,
    "before_delete",
    _block_sample_workflow_delete,
)
event.listen(
    EquipmentCalibrationImpactNonconformity,
    "before_update",
    _block_calibration_impact_link_mutation,
)
event.listen(
    EquipmentCalibrationImpactNonconformity,
    "before_delete",
    _block_sample_workflow_delete,
)


def _validate_sample_receipt_inspection_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("sample_id", "reviewed_by"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    if type(target.quantity_received) is not int or target.quantity_received <= 0:
        raise ValueError("quantity_received must be a positive integer")
    if type(target.identification_match) is not bool:
        raise ValueError("identification_match must be a boolean")
    if target.packaging_condition not in {"intact", "damaged", "unknown"}:
        raise ValueError("Invalid packaging_condition")
    if target.seal_condition is not None and target.seal_condition not in {"intact", "broken", "missing", "not_applicable", "unknown"}:
        raise ValueError("Invalid seal_condition")
    if target.decision not in {"accepted", "conditional", "rejected"}:
        raise ValueError("Invalid sample receipt decision")
    for field in ("condition_notes", "discrepancy_notes"):
        value = getattr(target, field, None)
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"{field} must be text")
            setattr(target, field, value.strip() or None)
    if target.decision in {"conditional", "rejected"} and not target.discrepancy_notes:
        raise ValueError("Conditional or rejected sample receipt requires discrepancy notes")
    if target.decision == "accepted":
        if (
            target.packaging_condition != "intact"
            or target.seal_condition not in {"intact", "not_applicable"}
            or not target.identification_match
        ):
            raise ValueError("Sample receipt cannot be accepted with unresolved packaging, seal or identification issues; record an intact or explicitly not-applicable seal")
        if target.discrepancy_notes:
            raise ValueError("Accepted sample receipt cannot contain unresolved discrepancy notes")
    target.reviewed_at = target.reviewed_at or utcnow()
    if target.reviewed_at.tzinfo is None or target.reviewed_at.utcoffset() is None:
        raise ValueError("reviewed_at must be timezone-aware")
    if target.reviewed_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("Sample receipt inspection timestamp cannot be in the future")
    sample = connection.execute(
        text("SELECT quantity, status, receipt_status FROM samples WHERE id = :id"),
        {"id": target.sample_id},
    ).mappings().first()
    if sample is None or sample["status"] != "received" or sample["receipt_status"] != "pending":
        raise ValueError("Sample receipt inspection requires a newly registered pending sample")
    if target.quantity_received > sample["quantity"]:
        raise ValueError("Received quantity cannot exceed the declared sample quantity")
    if target.decision == "accepted" and target.quantity_received != sample["quantity"]:
        raise ValueError("Unconditional sample acceptance requires exact declared quantity")


def _validate_sample_custody_transfer_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("sample_id", "sender_user_id", "recipient_user_id"):
        value = getattr(target, field, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field} must be a positive integer")
    if target.sender_user_id == target.recipient_user_id:
        raise ValueError("Sample custody sender and recipient must be different users")
    for field in ("from_location", "to_location", "dispatch_condition"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if target.from_location.casefold() == target.to_location.casefold():
        raise ValueError("Custody transfer source and destination must differ")
    target.status = target.status or "pending"
    if target.status != "pending" or target.received_condition is not None or target.decision_notes is not None or target.confirmed_at is not None:
        raise ValueError("New sample custody transfer must start pending without receipt confirmation")
    target.created_at = target.created_at or utcnow()
    if target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("created_at must be timezone-aware")
    sample = connection.execute(
        text("SELECT current_location, status, receipt_status FROM samples WHERE id = :id"),
        {"id": target.sample_id},
    ).mappings().first()
    if sample is None or sample["receipt_status"] != "accepted" or sample["status"] in {"disposed", "rejected", "quarantined", "destroyed", "returned"}:
        raise ValueError("Custody transfer requires an accepted sample that remains in custody")
    if sample["current_location"] and sample["current_location"].strip().casefold() != target.from_location.casefold():
        raise ValueError("Custody transfer source must match the sample's recorded current location")
    active = connection.execute(
        text("SELECT id FROM sample_custody_transfers WHERE sample_id = :id AND status = 'pending' LIMIT 1"),
        {"id": target.sample_id},
    ).first()
    if active is not None:
        raise ValueError("Sample already has a pending custody transfer")


def _block_sample_receipt_inspection_mutation(mapper, connection, target):
    raise ValueError("SampleReceiptInspection is append-only receipt evidence and cannot be updated")


def _guard_sample_custody_transfer_update(mapper, connection, target):
    state = inspect(target)
    status_history = state.attrs.status.history
    if not status_history.has_changes() or status_history.deleted != ["pending"] or status_history.added not in (["accepted"], ["rejected"]):
        raise ValueError("SampleCustodyTransfer only permits one pending-to-accepted/rejected decision")
    allowed = {"status", "received_condition", "decision_notes", "confirmed_at"}
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed.issubset(allowed):
        raise ValueError("SampleCustodyTransfer dispatch identity and custody route are immutable")
    if target.received_condition is None or not target.received_condition.strip() or target.confirmed_at is None:
        raise ValueError("SampleCustodyTransfer decision requires received condition and confirmation time")
    if target.confirmed_at.tzinfo is None or target.confirmed_at.utcoffset() is None:
        raise ValueError("SampleCustodyTransfer confirmation requires a timezone-aware timestamp")
    if target.status == "rejected" and not (target.decision_notes or "").strip():
        raise ValueError("A rejected custody transfer requires decision notes")


# Sample custody and lifecycle history is evidence and must remain append-only.
event.listen(SampleEvent, "before_insert", _validate_sample_event_insert)
event.listen(SampleEvent, "before_update", _block_sample_event_update)
event.listen(SampleEvent, "before_delete", _block_sample_event_delete)


def _block_equipment_evidence_update(mapper, connection, target):
    raise ValueError(f"{type(target).__name__} is append-only equipment evidence and cannot be updated")


def _block_equipment_evidence_delete(mapper, connection, target):
    raise ValueError(f"{type(target).__name__} is append-only equipment evidence and cannot be deleted")


for _equipment_evidence_model in (EquipmentCalibration, EquipmentCalibrationCertificateFile, EquipmentCheck, EquipmentMaintenance):
    event.listen(_equipment_evidence_model, "before_update", _block_equipment_evidence_update)
    event.listen(_equipment_evidence_model, "before_delete", _block_equipment_evidence_delete)

event.listen(SampleReceiptInspection, "before_insert", _validate_sample_receipt_inspection_insert)
event.listen(SampleReceiptInspection, "before_update", _block_sample_receipt_inspection_mutation)
event.listen(SampleReceiptInspection, "before_delete", _block_sample_workflow_delete)
event.listen(SampleCustodyTransfer, "before_insert", _validate_sample_custody_transfer_insert)
event.listen(SampleCustodyTransfer, "before_update", _guard_sample_custody_transfer_update)
event.listen(SampleCustodyTransfer, "before_delete", _block_sample_workflow_delete)


event.listen(EquipmentCalibration, "before_insert", _validate_equipment_calibration_insert)
event.listen(EquipmentCalibration, "before_update", _block_equipment_calibration_mutation)
event.listen(EquipmentCalibration, "before_delete", _block_equipment_calibration_mutation)
event.listen(EquipmentCalibrationCertificateFile, "before_insert", _validate_calibration_certificate_file_insert)
event.listen(EquipmentCalibrationCertificateFile, "before_update", _block_calibration_certificate_file_mutation)
event.listen(EquipmentCalibrationCertificateFile, "before_delete", _block_calibration_certificate_file_mutation)


event.listen(EquipmentCheck, "before_insert", _validate_equipment_check_insert)
event.listen(EquipmentCheck, "before_update", _block_equipment_check_mutation)
event.listen(EquipmentCheck, "before_delete", _block_equipment_check_mutation)
event.listen(EquipmentMaintenance, "before_insert", _validate_equipment_maintenance_insert)
event.listen(EquipmentMaintenance, "before_update", _block_equipment_maintenance_mutation)
event.listen(ControlledDocument, "before_insert", _validate_controlled_document_insert)
event.listen(ControlledDocument, "before_update", _guard_controlled_document_update)
event.listen(ControlledDocument, "before_delete", _block_controlled_document_delete)
event.listen(DocumentVersion, "before_insert", _validate_document_version_insert)
event.listen(DocumentVersion, "before_update", _guard_document_version_update)
event.listen(DocumentVersion, "before_delete", _block_document_version_delete)
event.listen(DocumentVersionFile, "before_insert", _validate_document_version_file_insert)
event.listen(DocumentVersionFile, "before_update", _block_document_version_file_mutation)
event.listen(DocumentVersionFile, "before_delete", _block_document_version_file_mutation)


event.listen(EquipmentMaintenance, "before_delete", _block_equipment_maintenance_mutation)
