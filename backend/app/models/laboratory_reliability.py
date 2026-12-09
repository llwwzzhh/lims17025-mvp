"""Customer-sample reliability testing records for an independent laboratory."""
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, Float, ForeignKey, ForeignKeyConstraint, Index, Integer, JSON, LargeBinary, String, Text, UniqueConstraint, event, inspect
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.mutable_json import NestedMutableDict


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LaboratoryReliabilityStudy(Base):
    __tablename__ = "laboratory_reliability_studies"
    __table_args__ = (
        UniqueConstraint("study_number", name="uq_laboratory_reliability_study_number"),
        Index("ix_lab_reliability_sample_status", "sample_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    study_number: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id"), index=True)
    aliquot_id: Mapped[int | None] = mapped_column(ForeignKey("sample_aliquots.id", ondelete="RESTRICT"), nullable=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    sample_quantity: Mapped[int] = mapped_column(Integer)
    test_standard: Mapped[str] = mapped_column(String(120))
    test_type: Mapped[str] = mapped_column(String(60), index=True)
    stress_conditions: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    planned_duration_hours: Mapped[float] = mapped_column(Float)
    planned_observation_hours: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    specification_revision: Mapped[str] = mapped_column(String(40))
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"))
    method_document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30), default="planned", index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryReliabilityObservation(Base):
    __tablename__ = "laboratory_reliability_observations"
    __table_args__ = (
        UniqueConstraint("study_id", "unit_identifier", "observation_time_hours", name="uq_lab_reliability_unit_timepoint"),
        Index("ix_lab_reliability_observation_result", "study_id", "result"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_studies.id", ondelete="RESTRICT"), index=True)
    unit_identifier: Mapped[str] = mapped_column(String(120), index=True)
    observation_time_hours: Mapped[float] = mapped_column(Float)
    result: Mapped[str] = mapped_column(String(20), index=True)
    measurements: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    measurement_time_basis: Mapped[str] = mapped_column(String(30), default="recorded_at_import", nullable=False)
    import_batch_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_reliability_import_batches.id"), nullable=True, index=True)
    source_file_row: Mapped[int | None] = mapped_column(Integer)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class LaboratoryReliabilityImportBatch(Base):
    __tablename__ = "laboratory_reliability_import_batches"
    __table_args__ = (Index("ix_lab_reliability_import_study_status", "study_id", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_studies.id"), index=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    file_format: Mapped[str] = mapped_column(String(10))
    content_type: Mapped[str | None] = mapped_column(String(200))
    file_size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    raw_file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    source_headers: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    column_mapping: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    parsed_rows: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    valid_count: Mapped[int] = mapped_column(Integer, default=0)
    invalid_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="previewed", index=True)
    imported_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    committed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))



class LaboratoryReliabilityEvent(Base):
    """Append-only lifecycle and interruption history for a reliability study."""
    __tablename__ = "laboratory_reliability_events"
    __table_args__ = (Index("ix_lab_reliability_event_study_time", "study_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_studies.id", ondelete="RESTRICT"), index=True)
    event_type: Mapped[str] = mapped_column(String(30), index=True)
    reason: Mapped[str | None] = mapped_column(Text)
    event_data: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LaboratoryReliabilityReport(Base):
    """Immutable, versioned report snapshot for an independent-lab reliability study."""
    __tablename__ = "laboratory_reliability_reports"
    __table_args__ = (
        UniqueConstraint("report_code", "version", name="uq_lab_reliability_report_code_version"),
        UniqueConstraint("supersedes_report_id", name="uq_lab_reliability_report_single_successor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_code: Mapped[str] = mapped_column(String(100), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    study_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_studies.id"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    content: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), nullable=False)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    revision_reason: Mapped[str | None] = mapped_column(Text)
    supersedes_report_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_reliability_reports.id"), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    technical_reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    technical_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LaboratoryReliabilityReportDelivery(Base):
    """Append-only evidence that an approved reliability report was delivered."""
    __tablename__ = "laboratory_reliability_report_deliveries"
    __table_args__ = (
        Index("ix_lab_rel_report_delivery_report_time", "report_id", "delivered_at"),
        UniqueConstraint("id", "report_id", name="uq_lab_rel_delivery_id_report"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_reports.id"), index=True)
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    recipient_name: Mapped[str] = mapped_column(String(200), nullable=False)
    recipient_email: Mapped[str | None] = mapped_column(String(320))
    evidence_reference: Mapped[str] = mapped_column(String(1000), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)
    delivered_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    delivered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LaboratoryReliabilityReportArtifact(Base):
    """Immutable exact PDF bytes issued for one reliability-report delivery."""
    __tablename__ = "laboratory_reliability_report_artifacts"
    __table_args__ = (
        UniqueConstraint("delivery_id", name="uq_lab_reliability_report_artifact_delivery"),
        ForeignKeyConstraint(
            ["delivery_id", "report_id"],
            ["laboratory_reliability_report_deliveries.id", "laboratory_reliability_report_deliveries.report_id"],
            name="fk_lab_rel_artifact_delivery_report",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_report_deliveries.id", ondelete="RESTRICT"), nullable=False)
    report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_reports.id", ondelete="RESTRICT"), nullable=False, index=True)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    pdf_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    pdf_content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LaboratoryReliabilityObservationCorrection(Base):
    """Append-only controlled correction proposal for a report observation."""
    __tablename__ = "laboratory_reliability_observation_corrections"
    __table_args__ = (
        Index("ix_lab_rel_obs_correction_report_status", "report_id", "status"),
        Index("ix_lab_rel_corr_observation_id", "observation_id"),
        Index("ix_lab_rel_corr_nonconformity_id", "nonconformity_id"),
        Index("ix_lab_rel_corr_impact_status", "impact_assessment_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_reports.id"), index=True)
    observation_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_observations.id"))
    nonconformity_id: Mapped[int | None] = mapped_column(ForeignKey("nonconformities.id"), nullable=True)
    impact_assessment_status: Mapped[str] = mapped_column(String(40), default="awaiting_approval", nullable=False)
    impact_assessment_decision: Mapped[str | None] = mapped_column(String(40))
    impact_assessment_notes: Mapped[str | None] = mapped_column(Text)
    impact_assessment_evidence_reference: Mapped[str | None] = mapped_column(String(1000))
    impact_assessed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    impact_assessed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    field_name: Mapped[str] = mapped_column(String(200), nullable=False)
    original_value: Mapped[Any] = mapped_column(JSON, nullable=True)
    proposed_value: Mapped[Any] = mapped_column(JSON, nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_reference: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="pending_review", index=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LaboratoryReliabilityReportNotice(Base):
    """Customer notice and acknowledgement for a superseded delivered report."""
    __tablename__ = "laboratory_reliability_report_notices"
    __table_args__ = (
        UniqueConstraint("original_delivery_id", name="uq_lab_rel_notice_original_delivery"),
        UniqueConstraint("replacement_delivery_id", name="uq_lab_rel_notice_replacement_delivery"),
        Index("ix_lab_rel_notice_redelivery_id", "replacement_delivery_id"),
        ForeignKeyConstraint(
            ["original_delivery_id", "original_report_id"],
            ["laboratory_reliability_report_deliveries.id", "laboratory_reliability_report_deliveries.report_id"],
            name="fk_lab_rel_notice_original_delivery_report",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["replacement_delivery_id", "replacement_report_id"],
            ["laboratory_reliability_report_deliveries.id", "laboratory_reliability_report_deliveries.report_id"],
            name="fk_lab_rel_notice_replacement_delivery_report",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    original_report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_reports.id"), nullable=False, index=True)
    replacement_report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_reports.id"), nullable=False, index=True)
    original_delivery_id: Mapped[int] = mapped_column(ForeignKey("laboratory_reliability_report_deliveries.id"), nullable=False, unique=True)
    replacement_delivery_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_reliability_report_deliveries.id"), nullable=True)
    recipient_name: Mapped[str] = mapped_column(String(200), nullable=False)
    recipient_email: Mapped[str | None] = mapped_column(String(320))
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="pending_notification", nullable=False, index=True)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notification_evidence_reference: Mapped[str | None] = mapped_column(String(1000))
    notification_notes: Mapped[str | None] = mapped_column(Text)
    notified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acknowledgement_reference: Mapped[str | None] = mapped_column(String(1000))
    acknowledgement_notes: Mapped[str | None] = mapped_column(Text)
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# Reliability lifecycle events are permanent audit evidence.
from sqlalchemy import event


def _guard_laboratory_reliability_study_update(mapper, connection, target):
    state = inspect(target)
    changed = {
        attribute.key for attribute in state.attrs
        if attribute.history.has_changes()
    }
    immutable = changed - {"status", "started_at", "completed_at"}
    if immutable:
        raise ValueError("LaboratoryReliabilityStudy approved plan and identity are immutable")
    status_history = state.attrs.status.history
    if not status_history.has_changes():
        if changed:
            raise ValueError("Reliability study timestamps can only change with a valid lifecycle transition")
        return
    old_status = status_history.deleted[0] if status_history.deleted else None
    if old_status == "planned" and target.status == "in_progress":
        if changed != {"status", "started_at"} or target.started_at is None or target.completed_at is not None:
            raise ValueError("Starting a reliability study requires a one-time start timestamp")
        return
    if old_status == "in_progress" and target.status == "paused":
        if changed != {"status"} or target.started_at is None or target.completed_at is not None:
            raise ValueError("Pausing a reliability study cannot alter its execution timestamps")
        return
    if old_status == "paused" and target.status == "in_progress":
        if changed != {"status"} or target.started_at is None or target.completed_at is not None:
            raise ValueError("Resuming a reliability study cannot alter its execution timestamps")
        return
    if old_status == "in_progress" and target.status == "completed":
        if changed != {"status", "completed_at"} or target.started_at is None or target.completed_at is None:
            raise ValueError("Completing a reliability study requires its original start and a completion timestamp")
        return
    raise ValueError("Laboratory reliability study lifecycle transition is not permitted")


def _block_laboratory_reliability_study_delete(mapper, connection, target):
    raise ValueError("LaboratoryReliabilityStudy history cannot be deleted")


event.listen(LaboratoryReliabilityStudy, "before_update", _guard_laboratory_reliability_study_update)
event.listen(LaboratoryReliabilityStudy, "before_delete", _block_laboratory_reliability_study_delete)


def _block_reliability_observation_mutation(mapper, connection, target):
    raise ValueError("Original reliability observations are immutable; use the controlled correction workflow")


def _block_reliability_observation_delete(mapper, connection, target):
    raise ValueError("Original reliability observations are retained as permanent laboratory evidence")


def _block_reliability_event_mutation(mapper, connection, target):
    raise ValueError("Laboratory reliability events are append-only and cannot be modified")


def _block_reliability_event_delete(mapper, connection, target):
    raise ValueError("Laboratory reliability events are append-only and cannot be deleted")


def _block_reliability_artifact_mutation(mapper, connection, target):
    raise ValueError("Issued reliability report PDF artifacts are immutable and cannot be modified")


def _block_reliability_artifact_delete(mapper, connection, target):
    raise ValueError("Issued reliability report PDF artifacts are immutable and cannot be deleted")


def _block_reliability_delivery_mutation(mapper, connection, target):
    raise ValueError("Reliability report delivery evidence is append-only and cannot be modified")


def _block_reliability_delivery_delete(mapper, connection, target):
    raise ValueError("Reliability report delivery evidence is append-only and cannot be deleted")


def _guard_reliability_report_snapshot_update(mapper, connection, target):
    """Permit lifecycle decisions while keeping the issued report snapshot immutable."""
    mutable_lifecycle_fields = {
        "status", "technical_reviewed_by", "technical_reviewed_at",
        "approved_by", "approved_at",
    }
    changed = {
        attribute.key
        for attribute in inspect(target).attrs
        if attribute.history.has_changes()
    }
    forbidden = changed - mutable_lifecycle_fields
    if forbidden:
        raise ValueError(
            "Reliability report identity and snapshot are immutable; create a revision instead: "
            + ", ".join(sorted(forbidden))
        )

    status_history = inspect(target).attrs.status.history
    if status_history.has_changes():
        old_status = status_history.deleted[0] if status_history.deleted else None
        new_status = status_history.added[0] if status_history.added else target.status
        allowed_transitions = {
            "draft": {"technical_review"},
            "technical_review": {"draft", "technically_reviewed"},
            "technically_reviewed": {"approved"},
            "approved": {"superseded"},
        }
        if old_status is None or new_status not in allowed_transitions.get(old_status, set()):
            raise ValueError(
                f"Invalid reliability report lifecycle transition: {old_status} -> {new_status}"
            )


def _block_reliability_report_delete(mapper, connection, target):
    raise ValueError("Reliability report history cannot be deleted; create a controlled revision instead")


def _guard_reliability_notice_update(mapper, connection, target):
    """Keep notice identity/evidence immutable except for one-way lifecycle recording."""
    state_fields = {
        "status", "notified_at", "notification_evidence_reference",
        "notification_notes", "notified_by", "acknowledged_at",
        "acknowledgement_reference", "acknowledgement_notes",
        "acknowledged_by", "replacement_delivery_id",
    }
    changed = {
        attribute.key
        for attribute in inspect(target).attrs
        if attribute.history.has_changes()
    }
    forbidden = changed - state_fields
    if forbidden:
        raise ValueError(
            "Reliability report notice identity is immutable: "
            + ", ".join(sorted(forbidden))
        )

    state_history = inspect(target).attrs.status.history
    old_status = state_history.deleted[0] if state_history.deleted else target.status
    new_status = state_history.added[0] if state_history.added else target.status
    allowed = {
        "pending_notification": {
            "notified_at", "notification_evidence_reference",
            "notification_notes", "notified_by",
        },
        "notified": {
            "acknowledged_at", "acknowledgement_reference",
            "acknowledgement_notes", "acknowledged_by",
        },
    }
    if old_status != new_status:
        expected_status = {
            "pending_notification": "notified",
            "notified": "acknowledged",
        }.get(old_status)
        if new_status != expected_status:
            raise ValueError("Reliability report notice has an invalid lifecycle transition")
        transition_fields = {"status", *allowed[old_status]}
        if changed - transition_fields - {"replacement_delivery_id"}:
            raise ValueError("Reliability report notice lifecycle evidence cannot be rewritten")
    elif changed - {"replacement_delivery_id"}:
        raise ValueError("Notice evidence can only be recorded during its lifecycle transition")

    replacement_history = inspect(target).attrs.replacement_delivery_id.history
    if replacement_history.has_changes():
        old_value = replacement_history.deleted[0] if replacement_history.deleted else None
        new_value = replacement_history.added[0] if replacement_history.added else None
        if old_value is not None or new_value is None:
            raise ValueError("Replacement delivery can only be linked once")
        if target.status not in {"notified", "acknowledged"}:
            raise ValueError("Replacement delivery can only be linked after customer notification")


def _block_reliability_notice_delete(mapper, connection, target):
    raise ValueError("Reliability report notice history cannot be deleted")


def _guard_reliability_import_batch_update(mapper, connection, target):
    """Keep the uploaded source and parsed preview fixed through one commit transition."""
    allowed = {"status", "committed_by", "committed_at"}
    changed = {
        attribute.key
        for attribute in inspect(target).attrs
        if attribute.history.has_changes()
    }
    if changed - allowed:
        raise ValueError(
            "Reliability import source and preview are immutable: "
            + ", ".join(sorted(changed - allowed))
        )
    if not changed:
        return
    status_history = inspect(target).attrs.status.history
    old_status = status_history.deleted[0] if status_history.deleted else target.status
    new_status = status_history.added[0] if status_history.added else target.status
    if old_status != "previewed" or new_status != "committed":
        raise ValueError("Reliability import batch only permits previewed -> committed")
    required = {"status", "committed_by", "committed_at"}
    if not required.issubset(changed) or target.committed_by is None or target.committed_at is None:
        raise ValueError("Committed reliability import requires actor and timestamp")


def _block_reliability_import_batch_delete(mapper, connection, target):
    raise ValueError("Reliability import source evidence cannot be deleted")


def _guard_reliability_correction_update(mapper, connection, target):
    """Freeze the correction proposal and permit only auditable one-way decisions."""
    review_fields = {"status", "reviewed_by", "reviewed_at", "review_notes"}
    approval_fields = {
        "status", "approved_by", "approved_at", "approval_notes",
        "impact_assessment_status", "nonconformity_id",
    }
    impact_fields = {
        "impact_assessment_status", "impact_assessment_decision",
        "impact_assessment_notes", "impact_assessment_evidence_reference",
        "impact_assessed_by", "impact_assessed_at", "nonconformity_id",
    }
    changed = {
        attribute.key
        for attribute in inspect(target).attrs
        if attribute.history.has_changes()
    }
    status_history = inspect(target).attrs.status.history
    old_status = status_history.deleted[0] if status_history.deleted else target.status
    new_status = status_history.added[0] if status_history.added else target.status

    if status_history.has_changes():
        allowed_status = {
            "pending_review": {"reviewed", "rejected"},
            "reviewed": {"approved"},
        }
        if new_status not in allowed_status.get(old_status, set()):
            raise ValueError("Reliability correction has an invalid lifecycle transition")
        allowed_fields = review_fields if old_status == "pending_review" else approval_fields
        if changed - allowed_fields:
            raise ValueError("Reliability correction proposal and decision evidence are immutable")
        if old_status == "pending_review" and new_status in {"reviewed", "rejected"}:
            required = {"reviewed_by", "reviewed_at"}
            if (
                not required.issubset(changed)
                or target.reviewed_by is None
                or target.reviewed_by == target.requested_by
            ):
                raise ValueError("Correction review requires an independent reviewer and timestamp")
        if old_status == "reviewed" and new_status == "approved":
            required = {"approved_by", "approved_at", "impact_assessment_status"}
            if (
                not required.issubset(changed)
                or target.approved_by is None
                or target.approved_by in {target.requested_by, target.reviewed_by}
                or target.approved_at is None
            ):
                raise ValueError("Correction approval requires a distinct approver, timestamp and impact state")
        return

    if changed & impact_fields:
        impact_history = inspect(target).attrs.impact_assessment_status.history
        old_impact = impact_history.deleted[0] if impact_history.deleted else target.impact_assessment_status
        new_impact = impact_history.added[0] if impact_history.added else target.impact_assessment_status
        allowed_impact = {
            "pending_assessment": {
                "assessed_no_additional_nc", "assessed_existing_nc",
                "follow_up_required", "nc_created",
            },
        }
        if old_status != "approved" or new_impact not in allowed_impact.get(old_impact, set()):
            raise ValueError("Reliability correction impact assessment is not a valid one-way transition")
        if changed - impact_fields:
            raise ValueError("Correction impact assessment cannot rewrite proposal or approval evidence")
        required = {
            "impact_assessment_status", "impact_assessment_decision",
            "impact_assessment_notes", "impact_assessment_evidence_reference",
            "impact_assessed_by", "impact_assessed_at",
        }
        if (
            not required.issubset(changed)
            or target.impact_assessed_by is None
            or target.impact_assessed_by in {target.requested_by, target.reviewed_by, target.approved_by}
            or target.impact_assessed_at is None
        ):
            raise ValueError("Correction impact assessment requires a distinct assessor and complete decision evidence")
        return

    raise ValueError("Reliability correction records are immutable outside controlled decisions")


def _block_reliability_correction_delete(mapper, connection, target):
    raise ValueError("Reliability correction history cannot be deleted")


event.listen(LaboratoryReliabilityObservation, "before_update", _block_reliability_observation_mutation)
event.listen(LaboratoryReliabilityObservation, "before_delete", _block_reliability_observation_delete)
event.listen(LaboratoryReliabilityEvent, "before_update", _block_reliability_event_mutation)
event.listen(LaboratoryReliabilityEvent, "before_delete", _block_reliability_event_delete)
event.listen(LaboratoryReliabilityReportArtifact, "before_update", _block_reliability_artifact_mutation)
event.listen(LaboratoryReliabilityReportArtifact, "before_delete", _block_reliability_artifact_delete)
event.listen(LaboratoryReliabilityReportDelivery, "before_update", _block_reliability_delivery_mutation)
event.listen(LaboratoryReliabilityReportDelivery, "before_delete", _block_reliability_delivery_delete)
event.listen(LaboratoryReliabilityReport, "before_update", _guard_reliability_report_snapshot_update)
event.listen(LaboratoryReliabilityReport, "before_delete", _block_reliability_report_delete)
event.listen(LaboratoryReliabilityReportNotice, "before_update", _guard_reliability_notice_update)
event.listen(LaboratoryReliabilityReportNotice, "before_delete", _block_reliability_notice_delete)
event.listen(LaboratoryReliabilityObservationCorrection, "before_update", _guard_reliability_correction_update)
event.listen(LaboratoryReliabilityObservationCorrection, "before_delete", _block_reliability_correction_delete)
event.listen(LaboratoryReliabilityImportBatch, "before_update", _guard_reliability_import_batch_update)
event.listen(LaboratoryReliabilityImportBatch, "before_delete", _block_reliability_import_batch_delete)
