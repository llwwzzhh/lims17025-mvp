"""Reliability, electrical characterization, package inspection and FA records."""
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, event, inspect
from sqlalchemy.orm import Mapped, mapped_column
from app.models.mutable_json import NestedMutableDict, NestedMutableList

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ICReliabilityStudy(Base):
    __tablename__ = "ic_reliability_studies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    study_number: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("ic_lots.id"), index=True)
    test_standard: Mapped[str] = mapped_column(String(120))
    test_type: Mapped[str] = mapped_column(String(60), index=True)
    sample_quantity: Mapped[int] = mapped_column(Integer)
    stress_conditions: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    planned_duration_hours: Mapped[float] = mapped_column(Float)
    planned_observation_hours: Mapped[list] = mapped_column(NestedMutableList.as_mutable(JSON), default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="planned", index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    equipment_id: Mapped[int | None] = mapped_column(ForeignKey("equipment.id"))
    method_document_id: Mapped[int | None] = mapped_column(ForeignKey("controlled_documents.id"), nullable=True)
    method_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICReliabilityObservation(Base):
    __tablename__ = "ic_reliability_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("ic_reliability_studies.id", ondelete="RESTRICT"), index=True)
    observation_time_hours: Mapped[float] = mapped_column(Float)
    unit_identifier: Mapped[str] = mapped_column(String(120), index=True)
    result: Mapped[str] = mapped_column(String(20), index=True)
    measurements: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    notes: Mapped[str | None] = mapped_column(Text)


class ICReliabilityReport(Base):
    """Immutable, versioned snapshot of a completed reliability study."""
    __tablename__ = "ic_reliability_reports"
    __table_args__ = (
        UniqueConstraint("report_code", "version", name="uq_ic_reliability_report_code_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_code: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    study_id: Mapped[int] = mapped_column(ForeignKey("ic_reliability_studies.id", ondelete="RESTRICT"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    content: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    technical_reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    technical_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revision_reason: Mapped[str | None] = mapped_column(String(2000))
    supersedes_report_id: Mapped[int | None] = mapped_column(ForeignKey("ic_reliability_reports.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICElectricalMeasurement(Base):
    __tablename__ = "ic_electrical_measurements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    lot_id: Mapped[int | None] = mapped_column(ForeignKey("ic_lots.id"), index=True)
    unit_identifier: Mapped[str] = mapped_column(String(120), index=True)
    parameter_code: Mapped[str] = mapped_column(String(100), index=True)
    parameter_name: Mapped[str] = mapped_column(String(200))
    measured_value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(40))
    lower_limit: Mapped[float | None] = mapped_column(Float)
    upper_limit: Mapped[float | None] = mapped_column(Float)
    specification_revision: Mapped[str] = mapped_column(String(40))
    verdict: Mapped[str] = mapped_column(String(20), index=True)
    test_conditions: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    equipment_id: Mapped[int | None] = mapped_column(ForeignKey("equipment.id"))
    method_document_id: Mapped[int | None] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str | None] = mapped_column(String(40))
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICPackageInspection(Base):
    __tablename__ = "ic_package_inspections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("ic_lots.id"), index=True)
    unit_identifier: Mapped[str] = mapped_column(String(120), index=True)
    package_type: Mapped[str] = mapped_column(String(100))
    inspection_item: Mapped[str] = mapped_column(String(160))
    result: Mapped[str] = mapped_column(String(20), index=True)
    defect_code: Mapped[str | None] = mapped_column(String(60))
    evidence_reference: Mapped[str | None] = mapped_column(String(500))
    inspection_data: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    method_document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str] = mapped_column(String(40))
    equipment_id: Mapped[int | None] = mapped_column(ForeignKey("equipment.id"))
    inspected_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    inspected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    disposition: Mapped[str] = mapped_column(String(30), default="pending")
    nonconformity_id: Mapped[int | None] = mapped_column(ForeignKey("nonconformities.id"))
    profile_id: Mapped[int | None] = mapped_column(ForeignKey("ic_package_inspection_profiles.id"))


class ICFailureAnalysisCase(Base):
    __tablename__ = "ic_failure_analysis_cases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_number: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    lot_id: Mapped[int | None] = mapped_column(ForeignKey("ic_lots.id"), index=True)
    unit_identifier: Mapped[str] = mapped_column(String(120), index=True)
    source_test_run_id: Mapped[int | None] = mapped_column(ForeignKey("ic_test_runs.id"))
    failure_symptom: Mapped[str] = mapped_column(Text)
    failure_mode: Mapped[str | None] = mapped_column(String(160), index=True)
    analysis_method: Mapped[str | None] = mapped_column(String(160))
    root_cause: Mapped[str | None] = mapped_column(Text)
    corrective_action: Mapped[str | None] = mapped_column(Text)
    effectiveness_verification: Mapped[str | None] = mapped_column(Text)
    evidence_references: Mapped[list] = mapped_column(NestedMutableList.as_mutable(JSON), default=list, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="open", index=True)
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ICFailureAnalysisEvent(Base):
    """Append-only timeline for FA case investigations and disposition changes."""

    __tablename__ = "ic_failure_analysis_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("ic_failure_analysis_cases.id", ondelete="RESTRICT"), index=True)
    event_type: Mapped[str] = mapped_column(String(40), index=True)
    event_data: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICFailureAnalysisEvidence(Base):
    """Immutable links from an FA case to controlled source records."""
    __tablename__ = "ic_failure_analysis_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("ic_failure_analysis_cases.id", ondelete="RESTRICT"), index=True)
    document_version_id: Mapped[int | None] = mapped_column(ForeignKey("document_versions.id", ondelete="RESTRICT"), index=True)
    raw_data_record_id: Mapped[int | None] = mapped_column(ForeignKey("raw_data_records.id", ondelete="RESTRICT"), index=True)
    reliability_observation_id: Mapped[int | None] = mapped_column(ForeignKey("ic_reliability_observations.id", ondelete="RESTRICT"), index=True)
    electrical_measurement_id: Mapped[int | None] = mapped_column(ForeignKey("ic_electrical_measurements.id", ondelete="RESTRICT"), index=True)
    package_inspection_id: Mapped[int | None] = mapped_column(ForeignKey("ic_package_inspections.id", ondelete="RESTRICT"), index=True)
    description: Mapped[str] = mapped_column(String(500))
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICFailureAnalysisAttachment(Base):
    """Immutable metadata for a private, content-addressed FA case attachment."""
    __tablename__ = "ic_failure_analysis_attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("ic_failure_analysis_cases.id", ondelete="RESTRICT"), index=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(100))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    storage_key: Mapped[str] = mapped_column(String(100), unique=True)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICPackageInspectionProfile(Base):
    __tablename__ = "ic_package_inspection_profiles"
    __table_args__ = (UniqueConstraint("profile_code", "revision", name="uq_pkg_inspection_profile_revision"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_code: Mapped[str] = mapped_column(String(80), index=True)
    revision: Mapped[str] = mapped_column(String(40))
    package_type: Mapped[str] = mapped_column(String(100), index=True)
    inspection_items: Mapped[list] = mapped_column(NestedMutableList.as_mutable(JSON), default=list, nullable=False)
    change_reason: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)



class ICPackageInspectionReport(Base):
    """Immutable snapshot and independent approval trail for package inspection reports."""
    __tablename__ = "ic_package_inspection_reports"
    __table_args__ = (
        UniqueConstraint("report_code", "version", name="uq_ic_package_inspection_report_code_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_code: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    lot_id: Mapped[int] = mapped_column(ForeignKey("ic_lots.id", ondelete="RESTRICT"), index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    content: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    technical_reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    technical_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revision_reason: Mapped[str | None] = mapped_column(String(2000))
    supersedes_report_id: Mapped[int | None] = mapped_column(ForeignKey("ic_package_inspection_reports.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

def _guard_reliability_study_update(mapper, connection, target):
    state = inspect(target)
    changed = {
        attribute.key for attribute in state.attrs
        if attribute.history.has_changes()
    }
    immutable = changed - {"status", "started_at", "completed_at"}
    if immutable:
        raise ValueError("ICReliabilityStudy approved plan and identity are immutable")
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
    if old_status == "in_progress" and target.status == "completed":
        if changed != {"status", "completed_at"} or target.started_at is None or target.completed_at is None:
            raise ValueError("Completing a reliability study requires its original start and a completion timestamp")
        return
    raise ValueError("Reliability study lifecycle permits only planned -> in_progress -> completed")


def _block_reliability_study_delete(mapper, connection, target):
    raise ValueError("ICReliabilityStudy history cannot be deleted")


event.listen(ICReliabilityStudy, "before_update", _guard_reliability_study_update)
event.listen(ICReliabilityStudy, "before_delete", _block_reliability_study_delete)


def _guard_package_inspection_evidence_update(mapper, connection, target):
    state = inspect(target)
    changed = {
        attribute.key for attribute in state.attrs
        if attribute.history.has_changes()
    }
    history = state.attrs.nonconformity_id.history
    if (
        changed != {"nonconformity_id"}
        or history.deleted != [None]
        or target.nonconformity_id is None
    ):
        raise ValueError("ICPackageInspection evidence is append-only; only one initial nonconformity link may be added")


def _guard_package_profile_update(mapper, connection, target):
    state = inspect(target)
    immutable = {
        "profile_code", "revision", "package_type", "inspection_items",
        "change_reason", "created_by", "created_at",
    }
    if any(state.attrs[name].history.has_changes() for name in immutable):
        raise ValueError("ICPackageInspectionProfile controlled content is immutable")
    status_history = state.attrs.status.history
    changed = {
        attribute.key for attribute in state.attrs
        if attribute.history.has_changes()
    }
    if not status_history.has_changes():
        if changed:
            raise ValueError("Package profile approval metadata can only change with a valid status transition")
        return
    old_status = status_history.deleted[0] if status_history.deleted else None
    if old_status == "draft" and target.status == "active":
        if changed != {"status", "approved_by", "approved_at"}:
            raise ValueError("Package profile activation requires a complete one-time approval")
        if target.approved_by is None or target.approved_by == target.created_by or target.approved_at is None:
            raise ValueError("Package profile activation requires an independent approver and timestamp")
        return
    if old_status == "active" and target.status == "superseded":
        if changed != {"status"} or target.approved_by is None or target.approved_at is None:
            raise ValueError("Only an approved package profile can be superseded without changing its approval")
        return
    raise ValueError("Package profile status transition is not permitted")


def _block_package_profile_delete(mapper, connection, target):
    raise ValueError("ICPackageInspectionProfile revision history cannot be deleted")


event.listen(ICPackageInspectionProfile, "before_update", _guard_package_profile_update)
event.listen(ICPackageInspectionProfile, "before_delete", _block_package_profile_delete)


def _block_semiconductor_evidence_mutation(mapper, connection, target):
    raise ValueError(f"{type(target).__name__} is append-only and cannot be updated")


def _block_semiconductor_evidence_delete(mapper, connection, target):
    raise ValueError(f"{type(target).__name__} is append-only and cannot be deleted")


def _guard_reliability_report_update(mapper, connection, target):
    allowed = {"status", "technical_reviewed_by", "technical_reviewed_at", "approved_by", "approved_at"}
    changed = {attribute.key for attribute in inspect(target).attrs if attribute.history.has_changes()}
    forbidden = changed - allowed
    if forbidden:
        raise ValueError(
            "ICReliabilityReport snapshot is immutable; cannot change: "
            + ", ".join(sorted(forbidden))
        )


def _guard_package_report_update(mapper, connection, target):
    """Keep the approved report snapshot immutable while allowing its approval trail to advance."""
    allowed = {
        "status",
        "technical_reviewed_by",
        "technical_reviewed_at",
        "approved_by",
        "approved_at",
    }
    changed = {attribute.key for attribute in inspect(target).attrs if attribute.history.has_changes()}
    forbidden = changed - allowed
    if forbidden:
        raise ValueError(
            "ICPackageInspectionReport snapshot is immutable; cannot change: "
            + ", ".join(sorted(forbidden))
        )


def _guard_failure_analysis_case_update(mapper, connection, target):
    state = inspect(target)
    changed = {
        attribute.key for attribute in state.attrs
        if attribute.history.has_changes()
    }
    immutable = {
        "case_number", "product_id", "lot_id", "unit_identifier",
        "source_test_run_id", "failure_symptom", "created_by", "created_at",
    }
    if changed & immutable:
        raise ValueError("ICFailureAnalysisCase identity and source scope are immutable")
    status_history = state.attrs.status.history
    if status_history.has_changes():
        old_status = status_history.deleted[0] if status_history.deleted else None
        if old_status != "open" or target.status != "closed":
            raise ValueError("ICFailureAnalysisCase permits only open -> closed")
        if changed != {"status", "closed_at"} or target.closed_at is None:
            raise ValueError("Closing an FA case can only record status and closure time")
        required = (
            target.failure_mode, target.analysis_method, target.root_cause,
            target.corrective_action, target.effectiveness_verification,
        )
        if any(not isinstance(value, str) or not value.strip() for value in required):
            raise ValueError("Closing an FA case requires complete analysis, corrective action and effectiveness evidence")
        return
    if target.status == "closed":
        raise ValueError("Closed ICFailureAnalysisCase records are immutable")
    if "closed_at" in changed:
        raise ValueError("FA case closure time can only be recorded during closure")


def _block_failure_analysis_case_delete(mapper, connection, target):
    raise ValueError("ICFailureAnalysisCase history cannot be deleted")


event.listen(ICFailureAnalysisCase, "before_update", _guard_failure_analysis_case_update)
event.listen(ICFailureAnalysisCase, "before_delete", _block_failure_analysis_case_delete)


for _immutable_semiconductor_model in (
    ICReliabilityObservation,
    ICElectricalMeasurement,
    ICFailureAnalysisEvent,
    ICFailureAnalysisEvidence,
    ICFailureAnalysisAttachment,
):
    event.listen(_immutable_semiconductor_model, "before_update", _block_semiconductor_evidence_mutation)
    event.listen(_immutable_semiconductor_model, "before_delete", _block_semiconductor_evidence_delete)

event.listen(ICPackageInspection, "before_update", _guard_package_inspection_evidence_update)
event.listen(ICPackageInspection, "before_delete", _block_semiconductor_evidence_delete)
event.listen(ICReliabilityReport, "before_update", _guard_reliability_report_update)
event.listen(ICReliabilityReport, "before_delete", _block_semiconductor_evidence_delete)
event.listen(ICPackageInspectionReport, "before_update", _guard_package_report_update)
event.listen(ICPackageInspectionReport, "before_delete", _block_semiconductor_evidence_delete)
