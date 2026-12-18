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


def _ic_quality_positive_id(value, field_name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")


def _ic_quality_aware(value, field_name):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


def _ic_quality_finite(value, field_name, *, positive=False, nonnegative=False):
    import math
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{field_name} must be a finite number")
    if positive and value <= 0:
        raise ValueError(f"{field_name} must be positive")
    if nonnegative and value < 0:
        raise ValueError(f"{field_name} must be non-negative")


def _validate_ic_report_snapshot_insert(target, *, code_field, source_field, source_table):
    import hashlib
    import json
    content = target.content
    if not isinstance(content, dict):
        raise ValueError("IC report content must be a JSON object")
    digest = content.get("snapshot_sha256")
    if not isinstance(digest, str) or len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest):
        raise ValueError("IC report snapshot requires a valid SHA-256 integrity seal")
    payload = {key: value for key, value in content.items() if key != "snapshot_sha256"}
    try:
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("IC report snapshot must contain canonical JSON values") from exc
    if hashlib.sha256(canonical.encode("utf-8")).hexdigest() != digest:
        raise ValueError("IC report snapshot integrity seal does not match its content")


def _validate_reliability_report_insert(mapper, connection, target):
    from sqlalchemy import text
    _ic_quality_positive_id(target.study_id, "study_id")
    _ic_quality_positive_id(target.created_by, "created_by")
    if not isinstance(target.report_code, str) or not target.report_code.strip():
        raise ValueError("report_code cannot be blank")
    target.report_code = target.report_code.strip()
    if target.version is None:
        target.version = 1
    if type(target.version) is not int or target.version <= 0:
        raise ValueError("Reliability report version must be a positive integer")
    target.status = target.status or "draft"
    if target.status != "draft" or any(getattr(target, field, None) is not None for field in (
        "technical_reviewed_by", "technical_reviewed_at", "approved_by", "approved_at",
    )):
        raise ValueError("New reliability report must start as an unreviewed draft")
    if target.supersedes_report_id is None:
        if target.version != 1 or target.revision_reason is not None:
            raise ValueError("Initial reliability report must be version 1 without revision provenance")
    else:
        _ic_quality_positive_id(target.supersedes_report_id, "supersedes_report_id")
        if not isinstance(target.revision_reason, str) or not target.revision_reason.strip():
            raise ValueError("Reliability report revision requires a reason")
        source = connection.execute(
            text("SELECT report_code, version, study_id, status FROM ic_reliability_reports WHERE id = :id"),
            {"id": target.supersedes_report_id},
        ).mappings().first()
        if source is None or source["status"] != "approved" or source["report_code"] != target.report_code or source["study_id"] != target.study_id or target.version != source["version"] + 1:
            raise ValueError("Reliability report revision must supersede the latest approved version for the same study")
        target.revision_reason = target.revision_reason.strip()
    study = connection.execute(
        text("SELECT status FROM ic_reliability_studies WHERE id = :id"),
        {"id": target.study_id},
    ).mappings().first()
    if study is None or study["status"] != "completed":
        raise ValueError("Reliability report requires a completed study")
    target.created_at = target.created_at or utcnow()
    _ic_quality_aware(target.created_at, "created_at")
    _validate_ic_report_snapshot_insert(target, code_field="report_code", source_field="study_id", source_table="ic_reliability_studies")


def _validate_package_report_insert(mapper, connection, target):
    from sqlalchemy import text
    _ic_quality_positive_id(target.lot_id, "lot_id")
    _ic_quality_positive_id(target.created_by, "created_by")
    if not isinstance(target.report_code, str) or not target.report_code.strip():
        raise ValueError("report_code cannot be blank")
    target.report_code = target.report_code.strip()
    target.version = target.version or 1
    if type(target.version) is not int or target.version <= 0:
        raise ValueError("Package report version must be a positive integer")
    target.status = target.status or "draft"
    if target.status != "draft" or any(getattr(target, field, None) is not None for field in (
        "technical_reviewed_by", "technical_reviewed_at", "approved_by", "approved_at",
    )):
        raise ValueError("New package report must start as an unreviewed draft")
    if target.supersedes_report_id is None:
        if target.version != 1 or target.revision_reason is not None:
            raise ValueError("Initial package report must be version 1 without revision provenance")
    else:
        _ic_quality_positive_id(target.supersedes_report_id, "supersedes_report_id")
        if not isinstance(target.revision_reason, str) or not target.revision_reason.strip():
            raise ValueError("Package report revision requires a reason")
        source = connection.execute(
            text("SELECT report_code, version, lot_id, status FROM ic_package_inspection_reports WHERE id = :id"),
            {"id": target.supersedes_report_id},
        ).mappings().first()
        if source is None or source["status"] != "approved" or source["report_code"] != target.report_code or source["lot_id"] != target.lot_id or target.version != source["version"] + 1:
            raise ValueError("Package report revision must supersede the latest approved version for the same lot")
        target.revision_reason = target.revision_reason.strip()
    lot = connection.execute(
        text("SELECT status FROM ic_lots WHERE id = :id"), {"id": target.lot_id}
    ).mappings().first()
    if lot is None or lot["status"] == "hold":
        raise ValueError("Package report requires an existing lot that is not on quality hold")
    target.created_at = target.created_at or utcnow()
    _ic_quality_aware(target.created_at, "created_at")
    _validate_ic_report_snapshot_insert(target, code_field="report_code", source_field="lot_id", source_table="ic_lots")


def _validate_package_profile_insert(mapper, connection, target):
    _ic_quality_positive_id(target.created_by, "created_by")
    for field in ("profile_code", "revision", "package_type", "change_reason"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if len(target.change_reason) < 5:
        raise ValueError("Package profile change_reason must contain substantive details")
    items = target.inspection_items
    if not isinstance(items, list) or not items:
        raise ValueError("Package profile requires inspection items")
    codes = []
    normalized_items = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Package profile inspection items must be objects")
        for field in ("code", "name", "unit", "criteria_document_version"):
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"Package profile item {field} cannot be blank")
        _ic_quality_positive_id(item.get("criteria_document_id"), "criteria_document_id")
        if not isinstance(item.get("acceptance_criteria"), dict) or not item["acceptance_criteria"]:
            raise ValueError("Every package profile item requires acceptance criteria")
        if "required" in item and type(item["required"]) is not bool:
            raise ValueError("Package profile item required flag must be boolean")
        normalized_item = dict(item)
        for field in ("code", "name", "unit", "criteria_document_version"):
            normalized_item[field] = normalized_item[field].strip()
        code = normalized_item["code"].casefold()
        if code in codes:
            raise ValueError("Package profile inspection item codes must be unique")
        codes.append(code)
        normalized_items.append(normalized_item)
    target.inspection_items = normalized_items
    target.status = target.status or "draft"
    if target.status != "draft" or target.approved_by is not None or target.approved_at is not None:
        raise ValueError("New package inspection profile must start as an unapproved draft")
    target.created_at = target.created_at or utcnow()
    _ic_quality_aware(target.created_at, "created_at")


def _validate_reliability_study_insert(mapper, connection, target):
    import math
    from sqlalchemy import text
    for field in ("product_id", "lot_id", "equipment_id", "method_document_id", "created_by"):
        _ic_quality_positive_id(getattr(target, field, None), field)
    for field in ("study_number", "test_standard", "test_type", "method_version"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if type(target.sample_quantity) is not int or target.sample_quantity <= 0:
        raise ValueError("sample_quantity must be a positive integer")
    if not isinstance(target.stress_conditions, dict) or not target.stress_conditions:
        raise ValueError("Reliability study requires structured stress conditions")
    _ic_quality_finite(target.planned_duration_hours, "planned_duration_hours", positive=True)
    schedule = target.planned_observation_hours
    if not isinstance(schedule, list) or not schedule:
        raise ValueError("Reliability study requires an observation schedule")
    if any(isinstance(point, bool) or not isinstance(point, (int, float)) or not math.isfinite(point) or point < 0 or point > target.planned_duration_hours for point in schedule):
        raise ValueError("Reliability observation schedule must contain finite points within planned duration")
    if schedule != sorted(set(schedule)):
        raise ValueError("Reliability observation schedule must be unique and ascending")
    target.status = target.status or "planned"
    if target.status != "planned" or target.started_at is not None or target.completed_at is not None:
        raise ValueError("New reliability study must start planned without execution timestamps")
    target.created_at = target.created_at or utcnow()
    _ic_quality_aware(target.created_at, "created_at")
    row = connection.execute(
        text("SELECT l.product_id, l.quantity, l.status FROM ic_lots l WHERE l.id = :id"),
        {"id": target.lot_id},
    ).mappings().first()
    if row is None or row["product_id"] != target.product_id:
        raise ValueError("Reliability study lot must belong to the selected product")
    if target.sample_quantity > row["quantity"]:
        raise ValueError("Reliability study sample quantity cannot exceed lot quantity")
    if row["status"] == "hold":
        raise ValueError("Reliability study cannot be created for a quality-held lot")


def _validate_reliability_observation_insert(mapper, connection, target):
    from sqlalchemy import text
    _ic_quality_positive_id(target.study_id, "study_id")
    _ic_quality_positive_id(target.recorded_by, "recorded_by")
    _ic_quality_finite(target.observation_time_hours, "observation_time_hours", nonnegative=True)
    if not isinstance(target.unit_identifier, str) or not target.unit_identifier.strip():
        raise ValueError("unit_identifier cannot be blank")
    target.unit_identifier = target.unit_identifier.strip()
    if target.result not in {"pass", "fail", "invalid"}:
        raise ValueError("Invalid reliability observation result")
    if not isinstance(target.measurements, dict):
        raise ValueError("Reliability observation measurements must be an object")
    if target.notes is not None:
        if not isinstance(target.notes, str):
            raise ValueError("Reliability observation notes must be text")
        target.notes = target.notes.strip() or None
    target.observed_at = target.observed_at or utcnow()
    _ic_quality_aware(target.observed_at, "observed_at")
    study = connection.execute(
        text("SELECT status, started_at, sample_quantity, planned_duration_hours, planned_observation_hours FROM ic_reliability_studies WHERE id = :id"),
        {"id": target.study_id},
    ).mappings().first()
    if study is None or study["status"] != "in_progress" or study["started_at"] is None:
        raise ValueError("Reliability observation requires an in-progress study with a start time")
    schedule = study["planned_observation_hours"] or []
    if not any(abs(float(point) - float(target.observation_time_hours)) <= 1e-9 for point in schedule):
        raise ValueError("Reliability observation must match an approved checkpoint")
    started = study["started_at"]
    if started.tzinfo is None:
        raise ValueError("Reliability study start time must be timezone-aware")
    elapsed = (target.observed_at.astimezone(timezone.utc) - started.astimezone(timezone.utc)).total_seconds() / 3600
    if elapsed + 1e-9 < target.observation_time_hours:
        raise ValueError("Reliability observation checkpoint is not yet due")
    existing = connection.execute(
        text("SELECT COUNT(DISTINCT unit_identifier) AS unit_count FROM ic_reliability_observations WHERE study_id = :id"),
        {"id": target.study_id},
    ).mappings().first()
    if existing is not None:
        # The distinct-unit limit is checked by the API; the database guard below
        # prevents only an obviously exhausted plan from admitting a new unit.
        if existing["unit_count"] >= study["sample_quantity"]:
            known = connection.execute(
                text("SELECT 1 FROM ic_reliability_observations WHERE study_id = :id AND unit_identifier = :unit LIMIT 1"),
                {"id": target.study_id, "unit": target.unit_identifier},
            ).first()
            if known is None:
                raise ValueError("Reliability observation exceeds the approved distinct-unit sample plan")


def _validate_electrical_measurement_insert(mapper, connection, target):
    import math
    from sqlalchemy import text
    _ic_quality_positive_id(target.product_id, "product_id")
    _ic_quality_positive_id(target.recorded_by, "recorded_by")
    for field in ("lot_id", "equipment_id", "method_document_id"):
        value = getattr(target, field, None)
        if value is not None:
            _ic_quality_positive_id(value, field)
    for field in ("unit_identifier", "parameter_code", "parameter_name", "unit", "specification_revision"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    _ic_quality_finite(target.measured_value, "measured_value")
    for field in ("lower_limit", "upper_limit"):
        value = getattr(target, field, None)
        if value is not None:
            _ic_quality_finite(value, field)
    if target.lower_limit is None and target.upper_limit is None:
        raise ValueError("Electrical measurement requires at least one numeric specification limit")
    if target.lower_limit is not None and target.upper_limit is not None and target.lower_limit > target.upper_limit:
        raise ValueError("Electrical measurement lower limit cannot exceed upper limit")
    if not isinstance(target.test_conditions, dict):
        raise ValueError("Electrical test_conditions must be an object")
    if target.verdict not in {"pass", "fail"}:
        raise ValueError("Electrical measurement verdict must be pass or fail")
    expected = "pass"
    if target.lower_limit is not None and target.measured_value < target.lower_limit:
        expected = "fail"
    if target.upper_limit is not None and target.measured_value > target.upper_limit:
        expected = "fail"
    if target.verdict != expected:
        raise ValueError("Electrical measurement verdict must match its recorded value and limits")
    if (target.method_document_id is None) != (target.method_version is None):
        raise ValueError("Electrical measurement method document and version must be supplied together")
    if target.method_version is not None and not target.method_version.strip():
        raise ValueError("method_version cannot be blank")
    target.measured_at = target.measured_at or utcnow()
    _ic_quality_aware(target.measured_at, "measured_at")
    if target.lot_id is not None:
        row = connection.execute(
            text("SELECT product_id, status FROM ic_lots WHERE id = :id"),
            {"id": target.lot_id},
        ).mappings().first()
        if row is None or row["product_id"] != target.product_id or row["status"] == "hold":
            raise ValueError("Electrical measurement lot must belong to the product and not be on hold")


def _validate_package_inspection_insert(mapper, connection, target):
    from sqlalchemy import text
    for field in ("product_id", "lot_id", "method_document_id", "inspected_by", "profile_id"):
        _ic_quality_positive_id(getattr(target, field, None), field)
    if target.equipment_id is not None:
        _ic_quality_positive_id(target.equipment_id, "equipment_id")
    for field in ("unit_identifier", "package_type", "inspection_item", "method_version"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if target.result not in {"pass", "fail", "conditional", "not_applicable"}:
        raise ValueError("Invalid package inspection result")
    if not isinstance(target.inspection_data, dict):
        raise ValueError("Package inspection data must be an object")
    target.disposition = target.disposition or "pending"
    if target.disposition not in {"pending", "accept", "reject", "rework", "use_as_is"}:
        raise ValueError("Invalid package inspection disposition")
    if target.result == "fail":
        if target.disposition in {"accept", "use_as_is"}:
            raise ValueError("A failed package inspection cannot be accepted or used as-is")
        if not isinstance(target.defect_code, str) or not target.defect_code.strip():
            raise ValueError("A failed package inspection requires a defect code")
        if not target.evidence_reference and not target.inspection_data:
            raise ValueError("A failed package inspection requires traceable evidence")
    for field in ("defect_code", "evidence_reference"):
        value = getattr(target, field, None)
        if value is not None:
            if not isinstance(value, str):
                raise ValueError(f"{field} must be text")
            setattr(target, field, value.strip() or None)
    target.inspected_at = target.inspected_at or utcnow()
    _ic_quality_aware(target.inspected_at, "inspected_at")
    row = connection.execute(
        text("SELECT l.product_id, l.status, p.status AS profile_status, p.package_type AS profile_package_type, p.inspection_items FROM ic_lots l JOIN ic_package_inspection_profiles p ON p.id = :profile_id WHERE l.id = :lot_id"),
        {"lot_id": target.lot_id, "profile_id": target.profile_id},
    ).mappings().first()
    if row is None or row["product_id"] != target.product_id or row["status"] == "hold":
        raise ValueError("Package inspection lot must belong to the product and not be on hold")
    if row["profile_status"] != "active" or row["profile_package_type"] != target.package_type:
        raise ValueError("Package inspection requires an active profile for the exact package type")
    items = row["inspection_items"] or []
    if not any(isinstance(item, dict) and (item.get("name") == target.inspection_item or item.get("code") == target.inspection_item) for item in items):
        raise ValueError("Package inspection item must belong to the approved profile")


def _validate_failure_analysis_case_insert(mapper, connection, target):
    from sqlalchemy import text
    _ic_quality_positive_id(target.product_id, "product_id")
    _ic_quality_positive_id(target.created_by, "created_by")
    if target.lot_id is not None:
        _ic_quality_positive_id(target.lot_id, "lot_id")
    if target.source_test_run_id is not None:
        _ic_quality_positive_id(target.source_test_run_id, "source_test_run_id")
    if target.owner_user_id is not None:
        _ic_quality_positive_id(target.owner_user_id, "owner_user_id")
    for field in ("case_number", "unit_identifier", "failure_symptom"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if len(target.failure_symptom) < 5:
        raise ValueError("failure_symptom must contain substantive details")
    target.status = target.status or "open"
    if target.status != "open" or target.closed_at is not None:
        raise ValueError("New failure analysis case must start open")
    if any(getattr(target, field, None) is not None for field in (
        "failure_mode", "analysis_method", "root_cause", "corrective_action",
        "effectiveness_verification",
    )):
        raise ValueError("New failure analysis case cannot contain completed analysis or closure evidence")
    target.evidence_references = target.evidence_references or []
    if not isinstance(target.evidence_references, list):
        raise ValueError("FA evidence_references must be a list")
    target.created_at = target.created_at or utcnow()
    _ic_quality_aware(target.created_at, "created_at")
    product = connection.execute(
        text("SELECT id FROM ic_products WHERE id = :id"), {"id": target.product_id}
    ).first()
    if product is None:
        raise ValueError("Failure analysis case requires an existing product")
    if target.lot_id is not None:
        lot = connection.execute(
            text("SELECT product_id FROM ic_lots WHERE id = :id"), {"id": target.lot_id}
        ).mappings().first()
        if lot is None or lot["product_id"] != target.product_id:
            raise ValueError("Failure analysis case lot must belong to the selected product")
    if target.source_test_run_id is not None:
        run = connection.execute(
            text("SELECT r.lot_id, l.product_id FROM ic_test_runs r JOIN ic_lots l ON l.id = r.lot_id WHERE r.id = :id"),
            {"id": target.source_test_run_id},
        ).mappings().first()
        if run is None or run["product_id"] != target.product_id or (target.lot_id is not None and run["lot_id"] != target.lot_id):
            raise ValueError("Failure analysis source test run must match the selected product and lot")



def _validate_failure_analysis_evidence_insert(mapper, connection, target):
    from sqlalchemy import text
    _ic_quality_positive_id(target.case_id, "case_id")
    _ic_quality_positive_id(target.linked_by, "linked_by")
    if not isinstance(target.description, str) or not target.description.strip():
        raise ValueError("FA evidence description cannot be blank")
    target.description = target.description.strip()
    target.linked_at = target.linked_at or utcnow()
    _ic_quality_aware(target.linked_at, "linked_at")
    fields = (
        "document_version_id", "raw_data_record_id", "reliability_observation_id",
        "electrical_measurement_id", "package_inspection_id",
    )
    selected = [(field, getattr(target, field, None)) for field in fields if getattr(target, field, None) is not None]
    if len(selected) != 1:
        raise ValueError("FA evidence must reference exactly one source record")
    field, source_id = selected[0]
    _ic_quality_positive_id(source_id, field)
    case = connection.execute(
        text("SELECT product_id, lot_id, unit_identifier, status FROM ic_failure_analysis_cases WHERE id = :id"),
        {"id": target.case_id},
    ).mappings().first()
    if case is None or case["status"] != "open":
        raise ValueError("FA evidence can only be linked to an existing open case")
    if field == "document_version_id":
        source = connection.execute(
            text("SELECT id FROM document_versions WHERE id = :id"), {"id": source_id}
        ).first()
        if source is None:
            raise ValueError("FA evidence controlled document version does not exist")
        return
    if field == "raw_data_record_id":
        source = connection.execute(
            text("SELECT id FROM raw_data_records WHERE id = :id"), {"id": source_id}
        ).first()
        if source is None:
            raise ValueError("FA evidence raw data record does not exist")
        return
    if field == "reliability_observation_id":
        source = connection.execute(
            text("SELECT o.unit_identifier, s.product_id, s.lot_id FROM ic_reliability_observations o JOIN ic_reliability_studies s ON s.id = o.study_id WHERE o.id = :id"),
            {"id": source_id},
        ).mappings().first()
        source_product, source_lot, source_unit = (
            source["product_id"], source["lot_id"], source["unit_identifier"]
        ) if source else (None, None, None)
    elif field == "electrical_measurement_id":
        source = connection.execute(
            text("SELECT product_id, lot_id, unit_identifier FROM ic_electrical_measurements WHERE id = :id"),
            {"id": source_id},
        ).mappings().first()
        source_product, source_lot, source_unit = (
            source["product_id"], source["lot_id"], source["unit_identifier"]
        ) if source else (None, None, None)
    else:
        source = connection.execute(
            text("SELECT product_id, lot_id, unit_identifier FROM ic_package_inspections WHERE id = :id"),
            {"id": source_id},
        ).mappings().first()
        source_product, source_lot, source_unit = (
            source["product_id"], source["lot_id"], source["unit_identifier"]
        ) if source else (None, None, None)
    if source is None:
        raise ValueError("FA evidence source record does not exist")
    if source_product != case["product_id"]:
        raise ValueError("FA evidence source product does not match the case")
    if case["lot_id"] is not None and source_lot is not None and source_lot != case["lot_id"]:
        raise ValueError("FA evidence source lot does not match the case")
    if source_unit is not None and source_unit != case["unit_identifier"]:
        raise ValueError("FA evidence source unit does not match the case")


def _validate_failure_analysis_attachment_insert(mapper, connection, target):
    from pathlib import PurePosixPath
    from sqlalchemy import text
    _ic_quality_positive_id(target.case_id, "case_id")
    _ic_quality_positive_id(target.uploaded_by, "uploaded_by")
    if not isinstance(target.original_filename, str) or not target.original_filename.strip():
        raise ValueError("FA attachment filename cannot be blank")
    filename = target.original_filename.strip()
    if PurePosixPath(filename).name != filename or "/" in filename or "\\\\" in filename or "\x00" in filename:
        raise ValueError("FA attachment filename must be a safe basename")
    target.original_filename = filename
    if not isinstance(target.media_type, str) or not target.media_type.strip():
        raise ValueError("FA attachment media_type cannot be blank")
    if type(target.size_bytes) is not int or target.size_bytes <= 0:
        raise ValueError("FA attachment size_bytes must be a positive integer")
    if not isinstance(target.sha256, str) or len(target.sha256) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in target.sha256):
        raise ValueError("FA attachment SHA-256 must be a 64-character hexadecimal digest")
    target.sha256 = target.sha256.lower()
    if (
        not isinstance(target.storage_key, str)
        or len(target.storage_key) != 32
        or any(character not in "0123456789abcdef" for character in target.storage_key)
    ):
        raise ValueError("FA attachment storage_key must be a 32-character lowercase hexadecimal key")
    target.uploaded_at = target.uploaded_at or utcnow()
    _ic_quality_aware(target.uploaded_at, "uploaded_at")
    case = connection.execute(
        text("SELECT status FROM ic_failure_analysis_cases WHERE id = :id"),
        {"id": target.case_id},
    ).mappings().first()
    if case is None or case["status"] != "open":
        raise ValueError("FA attachments can only be added to an existing open case")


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
        _ic_quality_aware(target.started_at, "started_at")
        return
    if old_status == "in_progress" and target.status == "completed":
        if changed != {"status", "completed_at"} or target.started_at is None or target.completed_at is None:
            raise ValueError("Completing a reliability study requires its original start and a completion timestamp")
        _ic_quality_aware(target.started_at, "started_at")
        _ic_quality_aware(target.completed_at, "completed_at")
        if target.completed_at.astimezone(timezone.utc) <= target.started_at.astimezone(timezone.utc):
            raise ValueError("Reliability study completion must follow its start time")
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
        if type(target.approved_by) is not int or target.approved_by <= 0 or target.approved_by == target.created_by or target.approved_at is None:
            raise ValueError("Package profile activation requires an independent approver and timestamp")
        _ic_quality_aware(target.approved_at, "approved_at")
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
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    allowed = {"status", "technical_reviewed_by", "technical_reviewed_at", "approved_by", "approved_at"}
    forbidden = changed - allowed
    if forbidden:
        raise ValueError(
            "ICReliabilityReport snapshot is immutable; cannot change: "
            + ", ".join(sorted(forbidden))
        )
    history = state.attrs.status.history
    if not history.has_changes():
        if changed:
            raise ValueError("ICReliabilityReport review provenance can only change with a valid status transition")
        return
    previous = history.deleted[0] if history.deleted else None
    if previous == "draft" and target.status == "technical_reviewed":
        if changed != {"status", "technical_reviewed_by", "technical_reviewed_at"}:
            raise ValueError("Reliability report technical review requires complete independent provenance")
        _ic_quality_positive_id(target.technical_reviewed_by, "technical_reviewed_by")
        if target.technical_reviewed_by == target.created_by:
            raise ValueError("Reliability report author cannot review their own report")
        _ic_quality_aware(target.technical_reviewed_at, "technical_reviewed_at")
        return
    if previous == "technical_reviewed" and target.status == "approved":
        if changed != {"status", "approved_by", "approved_at"}:
            raise ValueError("Reliability report final approval requires complete independent provenance")
        _ic_quality_positive_id(target.approved_by, "approved_by")
        if target.approved_by in {target.created_by, target.technical_reviewed_by}:
            raise ValueError("Reliability report approver must be independent of author and technical reviewer")
        _ic_quality_aware(target.approved_at, "approved_at")
        return
    raise ValueError("Reliability report permits only draft -> technical_reviewed -> approved")


def _guard_package_report_update(mapper, connection, target):
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    allowed = {
        "status", "technical_reviewed_by", "technical_reviewed_at",
        "approved_by", "approved_at",
    }
    forbidden = changed - allowed
    if forbidden:
        raise ValueError(
            "ICPackageInspectionReport snapshot is immutable; cannot change: "
            + ", ".join(sorted(forbidden))
        )
    history = state.attrs.status.history
    if not history.has_changes():
        if changed:
            raise ValueError("ICPackageInspectionReport review provenance can only change with a valid status transition")
        return
    previous = history.deleted[0] if history.deleted else None
    if previous == "draft" and target.status == "technical_reviewed":
        if changed != {"status", "technical_reviewed_by", "technical_reviewed_at"}:
            raise ValueError("Package report technical review requires complete independent provenance")
        _ic_quality_positive_id(target.technical_reviewed_by, "technical_reviewed_by")
        if target.technical_reviewed_by == target.created_by:
            raise ValueError("Package report author cannot review their own report")
        _ic_quality_aware(target.technical_reviewed_at, "technical_reviewed_at")
        return
    if previous == "technical_reviewed" and target.status == "approved":
        if changed != {"status", "approved_by", "approved_at"}:
            raise ValueError("Package report final approval requires complete independent provenance")
        _ic_quality_positive_id(target.approved_by, "approved_by")
        if target.approved_by in {target.created_by, target.technical_reviewed_by}:
            raise ValueError("Package report approver must be independent of author and technical reviewer")
        _ic_quality_aware(target.approved_at, "approved_at")
        return
    raise ValueError("Package report permits only draft -> technical_reviewed -> approved")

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


event.listen(ICReliabilityStudy, "before_insert", _validate_reliability_study_insert)
event.listen(ICReliabilityObservation, "before_insert", _validate_reliability_observation_insert)
event.listen(ICElectricalMeasurement, "before_insert", _validate_electrical_measurement_insert)
event.listen(ICPackageInspection, "before_insert", _validate_package_inspection_insert)
event.listen(ICFailureAnalysisCase, "before_insert", _validate_failure_analysis_case_insert)


event.listen(ICFailureAnalysisEvidence, "before_insert", _validate_failure_analysis_evidence_insert)
event.listen(ICFailureAnalysisAttachment, "before_insert", _validate_failure_analysis_attachment_insert)


event.listen(ICPackageInspectionProfile, "before_insert", _validate_package_profile_insert)


event.listen(ICReliabilityReport, "before_insert", _validate_reliability_report_insert)
event.listen(ICPackageInspectionReport, "before_insert", _validate_package_report_insert)
