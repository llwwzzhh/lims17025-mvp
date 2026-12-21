"""Optocoupler-specific product specifications and test observations."""
from datetime import datetime, timezone
from typing import Any
import hashlib
import json

from sqlalchemy import event, inspect, text, Boolean
from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, ForeignKeyConstraint, Index, Integer, JSON, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.mutable_json import NestedMutableDict, NestedMutableList

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ICOptocouplerSpecification(Base):
    __tablename__ = "ic_optocoupler_specifications"
    __table_args__ = (UniqueConstraint("product_id", "specification_revision", name="uq_ic_opto_product_spec_revision"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    channel_count: Mapped[int | None] = mapped_column(Integer)
    output_topology: Mapped[str | None] = mapped_column(String(40))
    isolation_voltage_vrms: Mapped[float | None] = mapped_column(Float)
    ctr_min_percent: Mapped[float | None] = mapped_column(Float)
    ctr_max_percent: Mapped[float | None] = mapped_column(Float)
    led_forward_current_ma: Mapped[float | None] = mapped_column(Float)
    led_forward_voltage_max_v: Mapped[float | None] = mapped_column(Float)
    collector_emitter_voltage_max_v: Mapped[float | None] = mapped_column(Float)
    collector_current_max_ma: Mapped[float | None] = mapped_column(Float)
    collector_emitter_saturation_voltage_max_v: Mapped[float | None] = mapped_column(Float)
    dark_current_max_ua: Mapped[float | None] = mapped_column(Float)
    rise_time_max_us: Mapped[float | None] = mapped_column(Float)
    fall_time_max_us: Mapped[float | None] = mapped_column(Float)
    propagation_delay_max_us: Mapped[float | None] = mapped_column(Float)
    cmti_min_kv_per_us: Mapped[float | None] = mapped_column(Float)
    isolation_resistance_min_gohm: Mapped[float | None] = mapped_column(Float)
    input_output_capacitance_max_pf: Mapped[float | None] = mapped_column(Float)
    led_reverse_voltage_max_v: Mapped[float | None] = mapped_column(Float)
    collector_emitter_breakdown_min_v: Mapped[float | None] = mapped_column(Float)
    operating_temperature_min_c: Mapped[float | None] = mapped_column(Float)
    operating_temperature_max_c: Mapped[float | None] = mapped_column(Float)
    creepage_distance_min_mm: Mapped[float | None] = mapped_column(Float)
    clearance_distance_min_mm: Mapped[float | None] = mapped_column(Float)
    specification_revision: Mapped[str] = mapped_column(String(40))
    acceptance_limits: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    required_test_parameters: Mapped[list] = mapped_column(NestedMutableList.as_mutable(JSON), default=list, nullable=False)
    required_sample_quantity: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(1000))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICOptocouplerTestRecord(Base):
    __tablename__ = "ic_optocoupler_test_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("ic_lots.id"), index=True)
    unit_identifier: Mapped[str] = mapped_column(String(120), index=True)
    parameter_code: Mapped[str] = mapped_column(String(60), index=True)
    test_stage: Mapped[str] = mapped_column(String(30), default="other", nullable=False, index=True)
    measured_value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(30))
    lower_limit: Mapped[float | None] = mapped_column(Float)
    upper_limit: Mapped[float | None] = mapped_column(Float)
    verdict: Mapped[str] = mapped_column(String(20), index=True)
    test_conditions: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    equipment_id: Mapped[int | None] = mapped_column(ForeignKey("equipment.id"))
    method_document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str] = mapped_column(String(40))
    specification_revision: Mapped[str] = mapped_column(String(40))
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICOptocouplerRetest(Base):
    """Immutable link from a failed original observation to a separately recorded retest."""
    __tablename__ = "ic_optocoupler_retests"
    __table_args__ = (
        UniqueConstraint("retest_test_record_id", name="uq_ic_opto_retest_record"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    original_test_record_id: Mapped[int] = mapped_column(ForeignKey("ic_optocoupler_test_records.id", ondelete="RESTRICT"), index=True)
    retest_test_record_id: Mapped[int] = mapped_column(ForeignKey("ic_optocoupler_test_records.id", ondelete="RESTRICT"), index=True)
    reason: Mapped[str] = mapped_column(String(1000))
    initiated_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICOptocouplerReport(Base):
    """Versioned, immutable snapshot of an optocoupler lot test report."""
    __tablename__ = "ic_optocoupler_reports"
    __table_args__ = (
        UniqueConstraint("report_code", "version", name="uq_ic_opto_report_code_version"),
        UniqueConstraint("supersedes_report_id", name="uq_ic_opto_report_single_successor"),
        CheckConstraint(
            "supersedes_report_id IS NULL OR supersedes_report_id <> id",
            name="ck_ic_opto_report_not_own_predecessor",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_code: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id", ondelete="RESTRICT"), index=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("ic_lots.id", ondelete="RESTRICT"), index=True)
    specification_revision: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    content: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), nullable=False, active_history=True)
    revision_reason: Mapped[str | None] = mapped_column(Text)
    supersedes_report_id: Mapped[int | None] = mapped_column(ForeignKey("ic_optocoupler_reports.id", ondelete="RESTRICT"), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    technical_reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    technical_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryOptocouplerTestRecord(Base):
    """Optocoupler measurements performed on customer-submitted laboratory samples."""
    __tablename__ = "laboratory_optocoupler_test_records"
    __table_args__ = (
        Index(
            "uq_lab_opto_import_batch_source_row",
            "import_batch_id", "source_file_row",
            unique=True,
            postgresql_where=text("import_batch_id IS NOT NULL AND source_file_row IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("test_tasks.id", ondelete="RESTRICT"), index=True)
    unit_identifier: Mapped[str] = mapped_column(String(120), index=True)
    parameter_code: Mapped[str] = mapped_column(String(60), index=True)
    test_stage: Mapped[str] = mapped_column(String(30), default="other", server_default="other", index=True)
    measured_value: Mapped[float] = mapped_column(Float)
    # Optional repeated readings from exported test-system data or controlled manual transcription.
    raw_readings: Mapped[list] = mapped_column(NestedMutableList.as_mutable(JSON), default=list, nullable=False)
    import_batch_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_import_batches.id", ondelete="RESTRICT"), index=True)
    source_file_row: Mapped[int | None] = mapped_column(Integer)
    measurement_time_basis: Mapped[str] = mapped_column(String(30), default="manual_entry", nullable=False)
    source_verdict: Mapped[str | None] = mapped_column(String(20))
    unit: Mapped[str] = mapped_column(String(30))
    lower_limit: Mapped[float | None] = mapped_column(Float)
    upper_limit: Mapped[float | None] = mapped_column(Float)
    verdict: Mapped[str] = mapped_column(String(20), index=True)
    failure_category: Mapped[str] = mapped_column(String(30), default="none", index=True)
    test_conditions: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"), index=True)
    method_document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str] = mapped_column(String(40))
    specification_revision: Mapped[str] = mapped_column(String(40))
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryOptocouplerReportTemplate(Base):
    """Versioned report presentation configuration; never stores an accreditation logo."""
    __tablename__ = "laboratory_optocoupler_report_templates"
    __table_args__ = (
        UniqueConstraint("template_code", "version", name="uq_lab_opto_report_template_version"),
        Index(
            "uq_lab_opto_report_template_active",
            "template_code",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        CheckConstraint("version > 0", name="ck_lab_opto_report_template_version_positive"),
        CheckConstraint("status IN ('draft', 'active', 'retired')", name="ck_lab_opto_report_template_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    template_code: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    config: Mapped[dict] = mapped_column(JSON, nullable=False)
    include_accreditation_mark_placeholder: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    activated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retired_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


def _validate_report_template_config(config: Any) -> None:
    if not isinstance(config, dict):
        raise ValueError("Report template config must be an object")
    allowed = {
        "title", "subtitle", "page_size", "orientation",
        "show_scope_assessment", "show_quality_checklist", "show_import_traceability",
        "footer_text",
    }
    if set(config) - allowed:
        raise ValueError("Report template config contains unsupported presentation fields")
    for field in ("title", "subtitle", "footer_text"):
        value = config.get(field)
        if value is not None and (
            not isinstance(value, str) or len(value.strip()) > (160 if field == "title" else 500)
            or any(ord(char) < 32 and char not in "\t\n" for char in value)
        ):
            raise ValueError(f"Report template {field} must be bounded plain text")
    if config.get("page_size", "A4") != "A4":
        raise ValueError("Only A4 report templates are currently supported")
    if config.get("orientation", "landscape") not in {"portrait", "landscape"}:
        raise ValueError("Report template orientation must be portrait or landscape")
    for field in ("show_scope_assessment", "show_quality_checklist", "show_import_traceability"):
        if field in config and type(config[field]) is not bool:
            raise ValueError(f"Report template {field} must be boolean")


def _validate_report_template_insert(mapper, connection, target) -> None:
    if (
        not isinstance(target.template_code, str)
        or not target.template_code.strip()
        or len(target.template_code.strip()) > 80
        or any(char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in target.template_code.strip().upper())
    ):
        raise ValueError("Report template code must be a bounded uppercase identifier")
    target.template_code = target.template_code.strip().upper()
    if type(target.version) is not int or target.version <= 0:
        raise ValueError("Report template version must be a positive integer")
    if not isinstance(target.name, str) or not target.name.strip() or len(target.name.strip()) > 120:
        raise ValueError("Report template name is required")
    target.name = target.name.strip()
    _validate_report_template_config(target.config)
    if type(target.include_accreditation_mark_placeholder) is not bool:
        raise ValueError("Accreditation mark placeholder control must be boolean")
    if target.status not in (None, "draft"):
        raise ValueError("New report templates must enter as drafts")
    target.status = "draft"
    if target.created_by is not None and (type(target.created_by) is not int or target.created_by <= 0):
        raise ValueError("Report template creator must be a positive user identifier")
    if target.activated_by is not None or target.activated_at is not None or target.retired_by is not None or target.retired_at is not None:
        raise ValueError("New report templates cannot contain activation or retirement provenance")
    target.created_at = target.created_at or utcnow()
    if target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("Report template creation time must be timezone-aware")


def _guard_report_template_update(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    status_history = state.attrs.status.history
    if not status_history.has_changes():
        if target.status != "draft" or changed - {"name", "config", "include_accreditation_mark_placeholder"}:
            raise ValueError("Only draft report template presentation settings can be edited")
        _validate_report_template_config(target.config)
        return
    old_status = status_history.deleted[0] if status_history.deleted else None
    if old_status == "draft" and target.status == "active":
        if (
            not changed.issubset({"status", "activated_by", "activated_at"})
            or not {"status", "activated_by", "activated_at"}.issubset(changed)
            or type(target.activated_by) is not int
            or target.activated_by <= 0
            or target.activated_by == target.created_by
            or not isinstance(target.activated_at, datetime)
            or target.activated_at.tzinfo is None
            or target.activated_at.utcoffset() is None
            or target.activated_at.astimezone(timezone.utc) > utcnow()
        ):
            raise ValueError("Report template activation requires independent, timezone-aware provenance")
        return
    if old_status == "active" and target.status == "retired":
        if (
            not changed.issubset({"status", "retired_by", "retired_at"})
            or not {"status", "retired_by", "retired_at"}.issubset(changed)
            or type(target.retired_by) is not int
            or target.retired_by <= 0
            or not isinstance(target.retired_at, datetime)
            or target.retired_at.tzinfo is None
            or target.retired_at.utcoffset() is None
            or target.retired_at.astimezone(timezone.utc) > utcnow()
        ):
            raise ValueError("Report template retirement requires a positive actor and timezone-aware provenance")
        return
    raise ValueError("Report template lifecycle permits only draft edit, activation and retirement")


def _block_report_template_delete(mapper, connection, target) -> None:
    raise ValueError("Report template versions are controlled records and cannot be deleted")


event.listen(LaboratoryOptocouplerReportTemplate, "before_insert", _validate_report_template_insert)
event.listen(LaboratoryOptocouplerReportTemplate, "before_update", _guard_report_template_update)
event.listen(LaboratoryOptocouplerReportTemplate, "before_delete", _block_report_template_delete)


class LaboratoryOptocouplerReport(Base):
    """Immutable, revision-controlled test report for a customer-submitted sample."""
    __tablename__ = "laboratory_optocoupler_reports"
    __table_args__ = (
        UniqueConstraint("report_code", "version", name="uq_laboratory_opto_report_code_version"),
        UniqueConstraint("supersedes_report_id", name="uq_lab_opto_report_single_successor"),
        UniqueConstraint("id", "report_code", name="uq_lab_opto_report_id_code"),
        CheckConstraint(
            "supersedes_report_id IS NULL OR supersedes_report_id != id",
            name="ck_lab_opto_report_not_own_predecessor",
        ),
        ForeignKeyConstraint(
            ["supersedes_report_id", "report_code"],
            ["laboratory_optocoupler_reports.id", "laboratory_optocoupler_reports.report_code"],
            name="fk_lab_opto_report_predecessor_code", ondelete="RESTRICT",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_code: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id", ondelete="RESTRICT"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id", ondelete="RESTRICT"), index=True)
    specification_revision: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    content: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), nullable=False)
    revision_reason: Mapped[str | None] = mapped_column(Text)
    recall_reason: Mapped[str | None] = mapped_column(Text)
    supersedes_report_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    technical_reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    technical_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryOptocouplerReportDelivery(Base):
    """Immutable evidence that an approved customer report was issued."""
    __tablename__ = "laboratory_optocoupler_report_deliveries"
    __table_args__ = (
        UniqueConstraint("id", "report_id", name="uq_lab_opto_delivery_id_report"),
        CheckConstraint(
            "replaces_delivery_id IS NULL OR replaces_delivery_id != id",
            name="ck_lab_opto_delivery_not_own_replacement",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"))
    channel: Mapped[str] = mapped_column(String(20))
    recipient_name: Mapped[str] = mapped_column(String(200))
    recipient_email: Mapped[str | None] = mapped_column(String(320))
    delivered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    evidence_reference: Mapped[str] = mapped_column(String(1000))
    notes: Mapped[str | None] = mapped_column(String(2000))
    delivered_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    replaces_delivery_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_report_deliveries.id", ondelete="RESTRICT"), nullable=True, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)



class LaboratoryOptocouplerLegacySnapshotVerification(Base):
    """Append-only independent attestation sealing a pre-digest historical report snapshot."""
    __tablename__ = "laboratory_optocoupler_legacy_snapshot_verifications"
    __table_args__ = (UniqueConstraint("report_id", name="uq_lab_opto_legacy_snapshot_verification_report"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), nullable=False)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_reference: Mapped[str] = mapped_column(String(1000), nullable=False)
    verification_notes: Mapped[str] = mapped_column(Text, nullable=False)
    verified_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LaboratoryOptocouplerLegacyDeliveryArtifact(Base):
    """Historical customer-issued PDF uploaded later and independently attested."""
    __tablename__ = "laboratory_optocoupler_legacy_delivery_artifacts"
    __table_args__ = (
        UniqueConstraint("delivery_id", name="uq_lab_opto_legacy_delivery_artifact"),
        ForeignKeyConstraint(["delivery_id", "report_id"], ["laboratory_optocoupler_report_deliveries.id", "laboratory_optocoupler_report_deliveries.report_id"], name="fk_lab_opto_legacy_artifact_delivery_report", ondelete="RESTRICT"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_report_deliveries.id", ondelete="RESTRICT"), nullable=False)
    report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), nullable=False, index=True)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    pdf_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    pdf_content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    evidence_reference: Mapped[str] = mapped_column(String(1000), nullable=False)
    verification_notes: Mapped[str] = mapped_column(Text, nullable=False)
    verified_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

class LaboratoryOptocouplerReportArtifact(Base):
    """Exact immutable PDF bytes issued with a customer report delivery."""
    __tablename__ = "laboratory_optocoupler_report_artifacts"
    __table_args__ = (
        UniqueConstraint("delivery_id", name="uq_lab_opto_report_artifact_delivery"),
        ForeignKeyConstraint(["delivery_id", "report_id"], ["laboratory_optocoupler_report_deliveries.id", "laboratory_optocoupler_report_deliveries.report_id"], name="fk_lab_opto_artifact_delivery_report", ondelete="RESTRICT"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_report_deliveries.id", ondelete="RESTRICT"))
    report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), index=True)
    snapshot_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    pdf_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    pdf_content: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryOptocouplerDataCorrection(Base):
    """Immutable proposed correction to a published customer-sample measurement."""
    __tablename__ = "laboratory_optocoupler_data_corrections"
    __table_args__ = (UniqueConstraint("report_id", "test_record_id", name="uq_lab_opto_correction_report_record"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), index=True)
    complaint_id: Mapped[int] = mapped_column(ForeignKey("laboratory_complaints.id", ondelete="RESTRICT"), index=True)
    test_record_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_test_records.id", ondelete="RESTRICT"), index=True)
    previous_values: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), nullable=False)
    corrected_values: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), nullable=False)
    reason: Mapped[str] = mapped_column(Text)
    evidence_reference: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)



class LaboratoryOptocouplerReportNotice(Base):
    """Immutable customer notification that a delivered report was superseded or recalled."""
    __tablename__ = "laboratory_optocoupler_report_notices"
    __table_args__ = (
        UniqueConstraint("original_delivery_id", "notice_type", name="uq_lab_opto_notice_delivery_type"),
        ForeignKeyConstraint(
            ["original_delivery_id", "original_report_id"],
            ["laboratory_optocoupler_report_deliveries.id", "laboratory_optocoupler_report_deliveries.report_id"],
            name="fk_lab_opto_notice_original_delivery_report", ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["replacement_delivery_id", "replacement_report_id"],
            ["laboratory_optocoupler_report_deliveries.id", "laboratory_optocoupler_report_deliveries.report_id"],
            name="fk_lab_opto_notice_replacement_delivery_report", ondelete="RESTRICT",
        ),
        CheckConstraint(
            "(notice_type = 'recalled' AND replacement_report_id IS NULL AND replacement_delivery_id IS NULL) "
            "OR (notice_type = 'superseded' AND replacement_report_id IS NOT NULL AND replacement_delivery_id IS NOT NULL)",
            name="ck_lab_opto_notice_replacement_pair",
        ),
        Index("ix_opto_notice_orig_report", "original_report_id"),
        Index("ix_opto_notice_repl_report", "replacement_report_id"),
        Index("ix_opto_notice_orig_delivery", "original_delivery_id"),
        Index("ix_opto_notice_repl_delivery", "replacement_delivery_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    original_report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), index=True)
    replacement_report_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), index=True, nullable=True)
    original_delivery_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_report_deliveries.id", ondelete="RESTRICT"))
    replacement_delivery_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_report_deliveries.id", ondelete="RESTRICT"), index=True, nullable=True)
    notice_type: Mapped[str] = mapped_column(String(20), default="superseded")
    channel: Mapped[str] = mapped_column(String(20))
    recipient_name: Mapped[str] = mapped_column(String(200))
    recipient_email: Mapped[str | None] = mapped_column(String(320))
    notified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    evidence_reference: Mapped[str] = mapped_column(String(1000))
    notes: Mapped[str | None] = mapped_column(String(2000))
    notified_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryOptocouplerReportNoticeFollowUpEvent(Base):
    """Append-only customer response, escalation and response-deadline evidence."""
    __tablename__ = "laboratory_optocoupler_report_notice_follow_up_events"
    __table_args__ = (
        Index("ix_lab_opto_notice_followup_notice", "notice_id", "id"),
        CheckConstraint(
            "event_type IN ('opened', 'acknowledged', 'disputed', 'escalated')",
            name="ck_lab_opto_notice_followup_event_type",
        ),
        CheckConstraint(
            "(event_type = 'opened' AND response_due_at IS NOT NULL AND evidence_reference IS NULL) "
            "OR (event_type IN ('acknowledged', 'disputed', 'escalated') AND response_due_at IS NULL "
            "AND evidence_reference IS NOT NULL AND length(trim(evidence_reference)) >= 5)",
            name="ck_lab_opto_notice_followup_event_payload",
        ),
        CheckConstraint("length(trim(notes)) >= 10", name="ck_lab_opto_notice_followup_notes"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    notice_id: Mapped[int] = mapped_column(
        ForeignKey("laboratory_optocoupler_report_notices.id", ondelete="RESTRICT"),
        nullable=False,
    )
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    response_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evidence_reference: Mapped[str | None] = mapped_column(String(1000))
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LaboratoryOptocouplerReportDisputeQualityLink(Base):
    """Immutable link from a customer dispute to its complaint/NCR/CAPA quality workflow."""
    __tablename__ = "laboratory_optocoupler_report_dispute_quality_links"
    __table_args__ = (
        UniqueConstraint("follow_up_event_id", name="uq_lab_opto_dispute_quality_event"),
        CheckConstraint("capa_action_id IS NULL OR nonconformity_id IS NOT NULL",
                        name="ck_lab_opto_dispute_capa_requires_nc"),
        Index("ix_lab_opto_dispute_quality_complaint", "complaint_id"),
        CheckConstraint("length(trim(linkage_reason)) >= 10", name="ck_lab_opto_dispute_link_reason"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    follow_up_event_id: Mapped[int] = mapped_column(
        ForeignKey("laboratory_optocoupler_report_notice_follow_up_events.id", ondelete="RESTRICT"),
        nullable=False,
    )
    complaint_id: Mapped[int] = mapped_column(
        ForeignKey("laboratory_complaints.id", ondelete="RESTRICT"), nullable=False,
    )
    nonconformity_id: Mapped[int | None] = mapped_column(
        ForeignKey("nonconformities.id", ondelete="RESTRICT"),
    )
    capa_action_id: Mapped[int | None] = mapped_column(
        ForeignKey("capa_actions.id", ondelete="RESTRICT"),
    )
    linkage_reason: Mapped[str] = mapped_column(Text, nullable=False)
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LaboratoryOptocouplerImportTemplate(Base):
    """Versioned, audited column mapping for a named test-system export format."""
    __tablename__ = "laboratory_optocoupler_import_templates"
    __table_args__ = (UniqueConstraint("template_code", "version", name="uq_laboratory_opto_import_template_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    template_code: Mapped[str] = mapped_column(String(80), index=True)
    name: Mapped[str] = mapped_column(String(120))
    source_system: Mapped[str] = mapped_column(String(120))
    file_format: Mapped[str] = mapped_column(String(10), default="any")
    version: Mapped[int] = mapped_column(Integer, default=1)
    column_mapping: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    activated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LaboratoryOptocouplerRetest(Base):
    """Immutable relationship between an original failed result and a separately imported retest."""
    __tablename__ = "laboratory_optocoupler_retests"
    __table_args__ = (
        UniqueConstraint("original_test_record_id", name="uq_lab_opto_retest_single_followup"),
        UniqueConstraint("retest_test_record_id", name="uq_lab_opto_retest_record"),
        CheckConstraint(
            "original_test_record_id != retest_test_record_id",
            name="ck_lab_opto_retest_not_self",
        ),
        Index("ix_lab_opto_retest_original", "original_test_record_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    original_test_record_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_test_records.id", ondelete="RESTRICT"))
    retest_test_record_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_test_records.id", ondelete="RESTRICT"), index=True)
    reason: Mapped[str] = mapped_column(String(1000))
    initiated_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EquipmentCalibrationRetestWorkItem(Base):
    """Controlled retest execution and independent review for a calibration impact action."""
    __tablename__ = "equipment_calibration_retest_work_items"
    __table_args__ = (
        UniqueConstraint("report_action_id", name="uq_calibration_retest_action"),
        Index("ix_cal_retest_report_action", "report_action_id"),
        Index("ix_cal_retest_assessment", "assessment_id"),
        Index("ix_cal_retest_report", "report_id"),
        Index("ix_cal_retest_original_record", "original_test_record_id"),
        Index("ix_cal_retest_assigned_to", "assigned_to"),
        Index("ix_cal_retest_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_action_id: Mapped[int] = mapped_column(ForeignKey("equipment_calibration_impact_report_actions.id", ondelete="RESTRICT"))
    assessment_id: Mapped[int] = mapped_column(ForeignKey("equipment_calibration_impact_assessments.id", ondelete="RESTRICT"))
    report_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), index=True)
    original_test_record_id: Mapped[int] = mapped_column(ForeignKey("laboratory_optocoupler_test_records.id", ondelete="RESTRICT"), index=True)
    assigned_to: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="assigned")
    retest_test_record_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_test_records.id", ondelete="RESTRICT"), nullable=True, unique=True)
    import_batch_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_import_batches.id", ondelete="RESTRICT"), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)
    completed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LaboratoryOptocouplerImportBatch(Base):
    """Immutable source-file evidence and validated staging area for exported test-system data."""
    __tablename__ = "laboratory_optocoupler_import_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    original_filename: Mapped[str] = mapped_column(String(255))
    file_format: Mapped[str] = mapped_column(String(10))
    content_type: Mapped[str | None] = mapped_column(String(200))
    file_size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    raw_file_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    column_mapping: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    source_headers: Mapped[list] = mapped_column(NestedMutableList.as_mutable(JSON), default=list, nullable=False)
    template_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_import_templates.id"), nullable=True, index=True)
    template_snapshot: Mapped[dict] = mapped_column(NestedMutableDict.as_mutable(JSON), default=dict, nullable=False)
    retest_of_record_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_test_records.id", ondelete="RESTRICT"), nullable=True, index=True)
    retest_reason: Mapped[str | None] = mapped_column(String(1000))
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    equipment_id: Mapped[int] = mapped_column(ForeignKey("equipment.id"))
    method_document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str] = mapped_column(String(40))
    specification_revision: Mapped[str] = mapped_column(String(40))
    parsed_rows: Mapped[list] = mapped_column(NestedMutableList.as_mutable(JSON), default=list, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    valid_count: Mapped[int] = mapped_column(Integer, default=0)
    invalid_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(20), default="previewed", index=True)
    imported_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    committed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def _guard_opto_import_batch_update(mapper, connection, target):
    """Freeze original import evidence; permit only the one-way preview-to-commit transition."""
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed:
        return
    status_history = state.attrs.status.history
    if not status_history.has_changes():
        raise ValueError("Optocoupler import batch evidence is immutable; updates require previewed -> committed")
    old_status = status_history.deleted[0] if status_history.deleted else None
    if (old_status, target.status) != ("previewed", "committed"):
        raise ValueError(
            f"Optocoupler import batch has an invalid status transition: {old_status!r} -> {target.status!r}"
        )
    permitted = {"status", "committed_by", "committed_at"}
    forbidden = changed - permitted
    if forbidden:
        raise ValueError(
            "Optocoupler import batch source evidence is immutable; cannot change: "
            + ", ".join(sorted(forbidden))
        )
    if (not isinstance(target.committed_by, int) or isinstance(target.committed_by, bool)
            or target.committed_by <= 0
            or target.committed_at is None
            or target.committed_at.tzinfo is None
            or target.committed_at.utcoffset() is None):
        raise ValueError("Committing an optocoupler import batch requires a positive actor and timezone-aware timestamp")


def _block_opto_import_batch_delete(mapper, connection, target):
    raise ValueError("Optocoupler import batch source evidence cannot be deleted")


def _block_opto_history_mutation(mapper, connection, target):
    raise ValueError(f"{type(target).__name__} is append-only and cannot be updated")


def _block_opto_history_delete(mapper, connection, target):
    raise ValueError(f"{type(target).__name__} is append-only and cannot be deleted")




def _guard_laboratory_opto_report_update(mapper, connection, target):
    """Enforce the report lifecycle even when callers bypass the API layer."""
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed:
        return

    allowed_content_seal = False
    if changed == {"content"}:
        history = state.attrs.content.history
        previous = history.deleted[0] if history.deleted else None
        previous_status = None
        previous_predecessor_id = None
        if connection is not None and target.id is not None:
            # Mutable JSON history may retain the deleted value but not lifecycle identity.
            # Read the persisted row before UPDATE to bind reassessment to the real draft predecessor.
            persisted = connection.execute(
                text(
                    "SELECT content, status, supersedes_report_id "
                    "FROM laboratory_optocoupler_reports WHERE id = :report_id"
                ),
                {"report_id": target.id},
            ).mappings().first()
            if persisted is not None:
                # The row read before UPDATE is the authoritative immutable baseline.
                # ORM mutable-JSON history may contain an empty placeholder or a value
                # affected by in-place mutation, so never use it for seal comparisons.
                previous = json.loads(json.dumps(persisted["content"], ensure_ascii=False, allow_nan=False))
                previous_status = persisted["status"]
                previous_predecessor_id = persisted["supersedes_report_id"]
        current = target.content or {}
        previous_content = json.loads(json.dumps(previous or {}, ensure_ascii=False, allow_nan=False))
        current_content = json.loads(json.dumps(current, ensure_ascii=False, allow_nan=False))
        digest = current_content.pop("snapshot_sha256", None)
        previous_digest = previous_content.pop("snapshot_sha256", None)
        canonical = json.dumps(current_content, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        allowed_content_seal = previous_digest is None and previous_content == current_content and digest == expected
        if (
            not allowed_content_seal
            and target.status == "draft"
            and target.supersedes_report_id is not None
            and previous_status == "draft"
            and previous_predecessor_id == target.supersedes_report_id
        ):
            # A corrected draft revision may only update its technical-scope reassessment.
            # Verify both persisted seals and require every other snapshot field to remain equivalent.
            previous_full = json.loads(json.dumps(previous or {}, ensure_ascii=False, allow_nan=False))
            current_full = json.loads(json.dumps(current, ensure_ascii=False, allow_nan=False))
            previous_digest = previous_full.pop("snapshot_sha256", None)
            current_digest = current_full.pop("snapshot_sha256", None)
            previous_canonical = json.dumps(previous_full, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
            current_canonical = json.dumps(current_full, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
            previous_expected = hashlib.sha256(previous_canonical.encode("utf-8")).hexdigest()
            current_expected = hashlib.sha256(current_canonical.encode("utf-8")).hexdigest()
            missing = object()
            previous_scope = previous_full.pop("technical_scope_assessment", missing)
            current_scope = current_full.pop("technical_scope_assessment", missing)
            allowed_content_seal = (
                previous_digest == previous_expected
                and current_digest == current_expected
                and previous_scope is not missing
                and current_scope is not missing
                and previous_scope != current_scope
                and previous_full == current_full
            )
    if allowed_content_seal:
        return

    status_history = state.attrs.status.history
    if not status_history.has_changes():
        raise ValueError(
            "LaboratoryOptocouplerReport lifecycle metadata can change only with a valid status transition"
        )
    old_status = status_history.deleted[0] if status_history.deleted else None
    transitions = {
        ("draft", "technical_review"): {"status"},
        ("technical_review", "draft"): {"status", "revision_reason"},
        ("technical_review", "technically_reviewed"): {
            "status", "technical_reviewed_by", "technical_reviewed_at", "revision_reason",
        },
        ("technically_reviewed", "approved"): {"status", "approved_by", "approved_at"},
        ("approved", "superseded"): {"status"},
        ("approved", "recalled"): {"status", "recall_reason"},
        ("superseded", "recalled"): {"status", "recall_reason"},
    }
    permitted = transitions.get((old_status, target.status))
    if permitted is None:
        raise ValueError(
            f"LaboratoryOptocouplerReport has an invalid status transition: {old_status!r} -> {target.status!r}"
        )
    forbidden = changed - permitted
    if forbidden:
        raise ValueError(
            "LaboratoryOptocouplerReport transition cannot change lifecycle or snapshot fields: "
            + ", ".join(sorted(forbidden))
        )

    def valid_actor(value):
        return isinstance(value, int) and not isinstance(value, bool) and value > 0

    def valid_lifecycle_time(value, not_before=None):
        if (
            not isinstance(value, datetime)
            or value.tzinfo is None
            or value.utcoffset() is None
        ):
            return False
        normalized = value.astimezone(timezone.utc)
        if normalized > utcnow():
            return False
        if not_before is not None and (
            not isinstance(not_before, datetime)
            or not_before.tzinfo is None
            or not_before.utcoffset() is None
            or normalized < not_before.astimezone(timezone.utc)
        ):
            return False
        return True

    if target.status == "technically_reviewed":
        if (not valid_actor(target.technical_reviewed_by)
                or target.technical_reviewed_by == target.created_by
                or not valid_lifecycle_time(target.technical_reviewed_at, target.created_at)):
            raise ValueError("Technical review acceptance requires an independent reviewer and chronological timezone-aware timestamp")
    if target.status == "approved":
        if (not valid_actor(target.approved_by)
                or target.approved_by in {target.created_by, target.technical_reviewed_by}
                or not valid_actor(target.technical_reviewed_by)
                or not valid_lifecycle_time(target.technical_reviewed_at, target.created_at)
                or not valid_lifecycle_time(target.approved_at, target.technical_reviewed_at)):
            raise ValueError("Report approval requires independent reviewer and approver attribution with chronological timezone-aware timestamps")
    if target.status == "recalled" and (
        not isinstance(target.recall_reason, str) or len(target.recall_reason.strip()) < 10
    ):
        raise ValueError("Report recall requires a specific reason of at least 10 characters")


def _guard_data_correction_update(mapper, connection, target):
    """Allow one controlled pending -> approved/rejected review, never rewrite evidence."""
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    allowed = {"status", "reviewed_by", "reviewed_at", "review_notes"}
    forbidden = changed - allowed
    if forbidden:
        raise ValueError(
            "LaboratoryOptocouplerDataCorrection source evidence is immutable; cannot change: "
            + ", ".join(sorted(forbidden))
        )
    status_history = state.attrs.status.history
    if not status_history.has_changes():
        raise ValueError("Correction review metadata can change only with a status transition")
    old_status = status_history.deleted[0] if status_history.deleted else None
    if old_status != "pending" or target.status not in {"approved", "rejected"}:
        raise ValueError("Correction review must make exactly one pending -> approved/rejected transition")
    if (
        target.reviewed_by is None
        or target.reviewed_by == target.requested_by
        or target.reviewed_at is None
        or not isinstance(target.review_notes, str)
        or len(target.review_notes.strip()) < 3
    ):
        raise ValueError("Correction review requires an independent reviewer, timestamp and reasoned notes")


def _block_test_record_mutation(mapper, connection, target):
    raise ValueError(f"{type(target).__name__} test evidence is append-only")


def _guard_import_batch_update(mapper, connection, target):
    allowed = {"parsed_rows", "valid_count", "invalid_count", "status", "committed_by", "committed_at"}
    state = inspect(target)
    changed = {
        attribute.key
        for attribute in state.attrs
        if attribute.history.has_changes()
    }
    forbidden = changed - allowed
    if forbidden:
        raise ValueError(
            "LaboratoryOptocouplerImportBatch source evidence is immutable; "
            f"cannot change: {', '.join(sorted(forbidden))}"
        )


def _block_import_batch_delete(mapper, connection, target):
    raise ValueError("LaboratoryOptocouplerImportBatch source evidence cannot be deleted")


event.listen(LaboratoryOptocouplerImportBatch, "before_update", _guard_import_batch_update)
event.listen(LaboratoryOptocouplerImportBatch, "before_delete", _block_import_batch_delete)

def _guard_import_template_update(mapper, connection, target):
    """Keep versioned source mappings immutable; permit activation state changes only."""
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    allowed = {"status", "activated_by", "activated_at"}
    forbidden = changed - allowed
    if forbidden:
        raise ValueError(
            "LaboratoryOptocouplerImportTemplate versioned mapping is immutable; cannot change: "
            + ", ".join(sorted(forbidden))
        )
    status_history = state.attrs.status.history
    if not status_history.has_changes():
        raise ValueError("Import template activation metadata can change only with a status transition")
    old_status = status_history.deleted[0] if status_history.deleted else None
    if (old_status, target.status) not in {("active", "inactive"), ("inactive", "active")}:
        raise ValueError(
            f"Import template has an invalid activation transition: {old_status!r} -> {target.status!r}"
        )
    if target.status == "active":
        if not target.activated_by or not target.activated_at:
            raise ValueError("Activating an import template requires an actor and activation timestamp")
        if not {"activated_by", "activated_at"}.issubset(changed):
            raise ValueError("Reactivating an import template requires fresh activation attribution")


def _block_import_template_delete(mapper, connection, target):
    raise ValueError("LaboratoryOptocouplerImportTemplate version history cannot be deleted")


event.listen(LaboratoryOptocouplerImportTemplate, "before_update", _guard_import_template_update)
event.listen(LaboratoryOptocouplerImportTemplate, "before_delete", _block_import_template_delete)

def _validate_calibration_retest_work_item_insert(mapper, connection, target):
    """Prevent direct ORM creation of a retest task with mismatched source records."""
    if target.status not in (None, "assigned"):
        raise ValueError("Calibration retest work items must be created in assigned status")
    identifiers = (
        target.report_action_id, target.assessment_id, target.report_id,
        target.original_test_record_id, target.assigned_to, target.created_by,
    )
    if any(type(value) is not int or value <= 0 for value in identifiers):
        raise ValueError("Calibration retest assignment requires positive integer relationship and actor identifiers")
    if connection is None:
        raise ValueError("Calibration retest assignment requires database relationship validation")
    row = connection.execute(
        text("""
            SELECT assessment.equipment_id,
                   assessment.candidate_test_record_ids,
                   assessment.affected_report_ids
            FROM equipment_calibration_impact_report_actions action
            JOIN equipment_calibration_impact_assessments assessment
              ON assessment.id = action.assessment_id
            JOIN equipment_calibrations calibration
              ON calibration.id = assessment.calibration_id
             AND calibration.equipment_id = assessment.equipment_id
            JOIN laboratory_optocoupler_reports report
              ON report.id = action.report_id
            JOIN laboratory_optocoupler_test_records original
              ON original.id = :original_id
             AND original.sample_id = report.sample_id
             AND original.equipment_id = assessment.equipment_id
             AND original.verdict = 'fail'
            WHERE action.id = :action_id
              AND action.assessment_id = :assessment_id
              AND action.report_id = :report_id
              AND action.action_type = 'retest'
              AND action.status = 'planned'
              AND assessment.status = 'reviewed'
        """),
        {
            "original_id": target.original_test_record_id,
            "action_id": target.report_action_id,
            "assessment_id": target.assessment_id,
            "report_id": target.report_id,
        },
    ).first()
    if row is None:
        raise ValueError("Calibration retest assignment must link a reviewed assessment, planned retest action, affected report, and failed result from the same equipment and sample")
    values = row._mapping if hasattr(row, "_mapping") else row
    candidate_ids = values["candidate_test_record_ids"]
    affected_report_ids = values["affected_report_ids"]
    if (
        not isinstance(candidate_ids, list)
        or target.original_test_record_id not in candidate_ids
        or not isinstance(affected_report_ids, list)
        or target.report_id not in affected_report_ids
    ):
        raise ValueError("Calibration retest assignment source records must be listed in the reviewed assessment snapshots")


def _guard_calibration_retest_work_item_update(mapper, connection, target):
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    status_history = state.attrs.status.history
    if not status_history.has_changes():
        raise ValueError("Calibration retest work item history can only change with a valid status transition")
    old_status = status_history.deleted[0] if status_history.deleted else None
    transition_fields = {
        ("assigned", "result_imported"): {"status", "retest_test_record_id", "import_batch_id"},
        ("result_imported", "reviewed"): {"status", "reviewed_by", "reviewed_at", "review_notes"},
        ("reviewed", "completed"): {"status", "completed_by", "completed_at"},
    }
    permitted = transition_fields.get((old_status, target.status))
    if permitted is None:
        raise ValueError(
            f"Calibration retest work item has an invalid status transition: {old_status!r} -> {target.status!r}"
        )
    forbidden = changed - permitted
    if forbidden:
        raise ValueError(
            "Calibration retest work item source and assignment fields are immutable; cannot change: "
            + ", ".join(sorted(forbidden))
        )

    def valid_actor(value):
        return type(value) is int and value > 0

    def aware(value):
        return (
            value is not None
            and value.tzinfo is not None
            and value.utcoffset() is not None
        )

    if (old_status, target.status) == ("assigned", "result_imported"):
        if (
            not valid_actor(target.retest_test_record_id)
            or not valid_actor(target.import_batch_id)
            or target.retest_test_record_id == target.original_test_record_id
        ):
            raise ValueError("Calibration retest result attachment requires distinct positive result and import identifiers")
        if connection is not None:
            linked = connection.execute(
                text("""
                    SELECT 1
                    FROM laboratory_optocoupler_test_records original
                    JOIN laboratory_optocoupler_test_records result
                      ON result.id = :result_id
                    JOIN laboratory_optocoupler_import_batches batch
                      ON batch.id = :batch_id
                    JOIN laboratory_optocoupler_retests retest
                      ON retest.original_test_record_id = original.id
                     AND retest.retest_test_record_id = result.id
                    JOIN equipment_calibration_impact_assessments assessment
                      ON assessment.id = :assessment_id
                    JOIN equipment_calibration_impact_report_actions action
                      ON action.id = :action_id
                    JOIN laboratory_optocoupler_reports report
                      ON report.id = :report_id
                    WHERE original.id = :original_id
                      AND original.verdict = 'fail'
                      AND original.sample_id = result.sample_id
                      AND original.equipment_id = assessment.equipment_id
                      AND report.sample_id = original.sample_id
                      AND assessment.status = 'reviewed'
                      AND action.assessment_id = assessment.id
                      AND action.report_id = report.id
                      AND action.action_type = 'retest'
                      AND batch.status = 'committed'
                      AND batch.retest_of_record_id = original.id
                      AND batch.imported_by = result.recorded_by
                      AND result.recorded_by = :assignee_id
                      AND result.import_batch_id = batch.id
                      AND result.equipment_id = assessment.equipment_id
                """),
                {
                    "result_id": target.retest_test_record_id,
                    "batch_id": target.import_batch_id,
                    "assessment_id": target.assessment_id,
                    "action_id": target.report_action_id,
                    "report_id": target.report_id,
                    "original_id": target.original_test_record_id,
                    "assignee_id": target.assigned_to,
                },
            ).first()
            if linked is None:
                raise ValueError("Calibration retest result, source batch, original record, assessment, and report relationships do not match")
    elif (old_status, target.status) == ("result_imported", "reviewed"):
        if (
            not valid_actor(target.reviewed_by)
            or target.reviewed_by in {target.created_by, target.assigned_to}
            or not aware(target.reviewed_at)
            or not isinstance(target.review_notes, str)
            or not target.review_notes.strip()
        ):
            raise ValueError("Calibration retest review requires an independent reviewer, notes, and timezone-aware timestamp")
        if connection is not None:
            reviewed_result = connection.execute(
                text("""
                    SELECT 1 FROM laboratory_optocoupler_test_records
                    WHERE id = :result_id AND verdict = 'pass'
                      AND recorded_by != :reviewer_id
                """),
                {"result_id": target.retest_test_record_id, "reviewer_id": target.reviewed_by},
            ).first()
            if reviewed_result is None:
                raise ValueError("Calibration retest review requires a passing result recorded by another person")
    elif (old_status, target.status) == ("reviewed", "completed"):
        if (
            not valid_actor(target.completed_by)
            or target.completed_by in {target.created_by, target.assigned_to, target.reviewed_by}
            or not aware(target.completed_at)
        ):
            raise ValueError("Calibration retest closure requires a third-party actor and timezone-aware timestamp")
        if connection is not None:
            completed_result = connection.execute(
                text("""
                    SELECT 1 FROM laboratory_optocoupler_test_records
                    WHERE id = :result_id AND verdict = 'pass'
                      AND recorded_by != :closer_id
                """),
                {"result_id": target.retest_test_record_id, "closer_id": target.completed_by},
            ).first()
            if completed_result is None:
                raise ValueError("Calibration retest closure requires a passing result recorded by another person")


def _block_calibration_retest_work_item_delete(mapper, connection, target):
    raise ValueError("Calibration retest work item history cannot be deleted")


event.listen(EquipmentCalibrationRetestWorkItem, "before_insert", _validate_calibration_retest_work_item_insert)
event.listen(EquipmentCalibrationRetestWorkItem, "before_update", _guard_calibration_retest_work_item_update)
event.listen(EquipmentCalibrationRetestWorkItem, "before_delete", _block_calibration_retest_work_item_delete)


def _validate_opto_report_notice_insert(mapper, connection, target):
    """Validate customer notice identity against the exact immutable delivery records."""
    for field in ("original_report_id", "original_delivery_id", "notified_by"):
        value = getattr(target, field)
        if type(value) is not int or value <= 0:
            raise ValueError("Customer report notice identifiers must be positive integers")
    if target.notice_type not in {"recalled", "superseded"}:
        raise ValueError("Customer report notice type must be recalled or superseded")
    if target.channel not in {"email", "portal", "physical"}:
        raise ValueError("Customer report notice channel is invalid")
    if not (target.recipient_name or "").strip():
        raise ValueError("Customer report notice requires the original delivery recipient")
    if target.channel == "email" and not (target.recipient_email or "").strip():
        raise ValueError("Email customer report notice requires the original recipient email")
    if len((target.evidence_reference or "").strip()) < 3:
        raise ValueError("Customer report notice requires traceable delivery evidence")
    if target.notified_at is None or target.notified_at.tzinfo is None or target.notified_at.utcoffset() is None:
        raise ValueError("Customer report notice timestamp must be timezone-aware")
    if target.notified_at > utcnow():
        raise ValueError("Customer report notice timestamp cannot be in the future")
    if target.created_at is None:
        target.created_at = utcnow()
    if target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("Customer report notice creation timestamp must be timezone-aware")
    if target.created_at > utcnow():
        raise ValueError("Customer report notice creation timestamp cannot be in the future")

    original = connection.execute(
        text(
            "SELECT d.report_id, d.recipient_name, d.recipient_email, r.status "
            "FROM laboratory_optocoupler_report_deliveries d "
            "JOIN laboratory_optocoupler_reports r ON r.id = d.report_id "
            "WHERE d.id = :delivery_id"
        ),
        {"delivery_id": target.original_delivery_id},
    ).mappings().first()
    if (
        original is None
        or original["report_id"] != target.original_report_id
        or original["recipient_name"].strip().casefold() != target.recipient_name.strip().casefold()
        or (original["recipient_email"] or "").strip().casefold()
            != (target.recipient_email or "").strip().casefold()
    ):
        raise ValueError("Customer notice must preserve the exact original delivery and recipient identity")

    if target.notice_type == "recalled":
        if (
            original["status"] != "recalled"
            or target.replacement_report_id is not None
            or target.replacement_delivery_id is not None
        ):
            raise ValueError("Recall notice requires a recalled original report and no replacement delivery")
        return

    for field in ("replacement_report_id", "replacement_delivery_id"):
        value = getattr(target, field)
        if type(value) is not int or value <= 0:
            raise ValueError("Supersession notice requires positive replacement report and delivery identifiers")
    replacement = connection.execute(
        text(
            "SELECT d.report_id, d.replaces_delivery_id, d.recipient_name, d.recipient_email, "
            "r.status, r.supersedes_report_id "
            "FROM laboratory_optocoupler_report_deliveries d "
            "JOIN laboratory_optocoupler_reports r ON r.id = d.report_id "
            "WHERE d.id = :delivery_id"
        ),
        {"delivery_id": target.replacement_delivery_id},
    ).mappings().first()
    if (
        original["status"] != "superseded"
        or replacement is None
        or replacement["report_id"] != target.replacement_report_id
        or replacement["replaces_delivery_id"] != target.original_delivery_id
        or replacement["supersedes_report_id"] != target.original_report_id
        or replacement["status"] != "approved"
        or replacement["recipient_name"].strip().casefold() != target.recipient_name.strip().casefold()
        or (replacement["recipient_email"] or "").strip().casefold()
            != (target.recipient_email or "").strip().casefold()
    ):
        raise ValueError("Supersession notice must match the exact approved replacement report, delivery and customer")


def _validate_opto_report_notice_follow_up_event_insert(mapper, connection, target):
    if target.event_type not in {"opened", "acknowledged", "disputed", "escalated"}:
        raise ValueError("Unsupported customer report notice follow-up event type")
    if len((target.notes or "").strip()) < 10:
        raise ValueError("Customer report notice follow-up requires substantive notes")
    if type(target.recorded_by) is not int or target.recorded_by <= 0:
        raise ValueError("Customer report notice follow-up actor must be a positive integer")
    if target.recorded_at is None or target.recorded_at.tzinfo is None or target.recorded_at.utcoffset() is None:
        raise ValueError("Customer report notice follow-up timestamp must be timezone-aware")
    if target.recorded_at > utcnow():
        raise ValueError("Customer report notice follow-up timestamp cannot be in the future")
    if target.event_type == "opened":
        deadline = target.response_due_at
        if (deadline is None or deadline.tzinfo is None or deadline.utcoffset() is None
                or deadline <= target.recorded_at or target.evidence_reference is not None):
            raise ValueError("Opening follow-up requires a future timezone-aware deadline and no response evidence")
    elif (target.response_due_at is not None
          or len((target.evidence_reference or "").strip()) < 5):
        raise ValueError("Customer response/escalation requires evidence and cannot change the original deadline")


def _validate_opto_report_notice_follow_up_sequence_insert(mapper, connection, target):
    """Enforce the customer-response event lifecycle even for direct ORM inserts."""
    if type(target.notice_id) is not int or target.notice_id <= 0:
        raise ValueError("Customer notice follow-up requires a positive notice identifier")
    notice = connection.execute(
        text(
            "SELECT id FROM laboratory_optocoupler_report_notices "
            "WHERE id = :notice_id FOR UPDATE"
        ),
        {"notice_id": target.notice_id},
    ).mappings().first()
    if notice is None:
        raise ValueError("Customer follow-up event must reference an existing notice")
    rows = connection.execute(
        text(
            "SELECT event_type, response_due_at, recorded_at "
            "FROM laboratory_optocoupler_report_notice_follow_up_events "
            "WHERE notice_id = :notice_id ORDER BY recorded_at, id"
        ),
        {"notice_id": target.notice_id},
    ).mappings().all()
    if not rows:
        if target.event_type != "opened":
            raise ValueError("Customer follow-up must be opened before a response or escalation is recorded")
        return
    if target.event_type == "opened":
        raise ValueError("Customer follow-up deadline can only be opened once")
    latest = rows[-1]
    latest_type = latest["event_type"]
    if latest_type in {"acknowledged", "disputed"}:
        raise ValueError("Customer follow-up cannot continue after a terminal customer response")
    previous_at = latest["recorded_at"]
    current_at = target.recorded_at
    if previous_at is not None and previous_at.tzinfo is None:
        previous_at = previous_at.replace(tzinfo=timezone.utc)
    if current_at < previous_at:
        raise ValueError("Customer follow-up events must follow their recorded timeline")
    if target.event_type == "escalated":
        deadline = next((row["response_due_at"] for row in rows if row["event_type"] == "opened"), None)
        if deadline is not None and deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
        if latest_type == "escalated" or deadline is None or current_at < deadline:
            raise ValueError("Customer follow-up can only be escalated once after its original deadline")
    elif target.event_type not in {"acknowledged", "disputed"}:
        raise ValueError("Unsupported customer follow-up lifecycle transition")


def _validate_opto_report_dispute_quality_link_insert(mapper, connection, target):
    for field in ("follow_up_event_id", "complaint_id", "linked_by"):
        value = getattr(target, field)
        if type(value) is not int or value <= 0:
            raise ValueError("Customer dispute quality link identifiers must be positive integers")
    if target.nonconformity_id is not None and (
        type(target.nonconformity_id) is not int or target.nonconformity_id <= 0
    ):
        raise ValueError("Customer dispute nonconformity identifier must be a positive integer")
    if target.capa_action_id is not None and (
        type(target.capa_action_id) is not int or target.capa_action_id <= 0
        or target.nonconformity_id is None
    ):
        raise ValueError("Customer dispute CAPA must reference a positive ID and a linked nonconformity")
    if len((target.linkage_reason or "").strip()) < 10:
        raise ValueError("Customer dispute quality link requires a substantive reason")
    if target.linked_at is None or target.linked_at.tzinfo is None or target.linked_at.utcoffset() is None:
        raise ValueError("Customer dispute quality link timestamp must be timezone-aware")
    if target.linked_at > utcnow():
        raise ValueError("Customer dispute quality link timestamp cannot be in the future")

    # The API performs the same checks, but the ORM guard must also prevent a
    # direct insert from attaching an unrelated complaint to a non-dispute event.
    lineage = connection.execute(
        text(
            "SELECT e.event_type, n.notice_type, c.status AS complaint_status, "
            "c.customer_id, c.sample_id AS complaint_sample_id, "
            "cr.report_code AS complaint_report_code, tr.report_code AS target_report_code, "
            "tr.sample_id AS target_sample_id, tr.content AS target_report_content "
            "FROM laboratory_optocoupler_report_notice_follow_up_events e "
            "JOIN laboratory_optocoupler_report_notices n ON n.id = e.notice_id "
            "JOIN laboratory_complaints c ON c.id = :complaint_id "
            "JOIN laboratory_optocoupler_reports cr ON cr.id = c.laboratory_report_id "
            "JOIN laboratory_optocoupler_reports tr ON tr.id = CASE "
            "WHEN n.notice_type = 'superseded' THEN n.replacement_report_id "
            "ELSE n.original_report_id END "
            "WHERE e.id = :event_id FOR UPDATE OF n"
        ),
        {"event_id": target.follow_up_event_id, "complaint_id": target.complaint_id},
    ).mappings().first()
    if lineage is None or lineage["event_type"] != "disputed":
        raise ValueError("Customer quality link must reference an existing disputed follow-up event and complaint")
    if lineage["complaint_status"] == "closed":
        raise ValueError("Customer dispute cannot be linked to an already closed complaint")
    if lineage["complaint_report_code"] != lineage["target_report_code"]:
        raise ValueError("Customer dispute complaint must belong to the same report version series")
    report_content = lineage["target_report_content"]
    customer_snapshot = report_content.get("customer") if isinstance(report_content, dict) else None
    report_customer_id = customer_snapshot.get("id") if isinstance(customer_snapshot, dict) else None
    if (
        type(report_customer_id) is not int
        or report_customer_id != lineage["customer_id"]
    ):
        raise ValueError("Customer dispute complaint must match the report customer snapshot")
    if (
        lineage["complaint_sample_id"] is not None
        and lineage["complaint_sample_id"] != lineage["target_sample_id"]
    ):
        raise ValueError("Customer dispute complaint sample must match the disputed report")

    if target.nonconformity_id is not None:
        nonconformity = connection.execute(
            text(
                "SELECT sample_id, status FROM nonconformities WHERE id = :nonconformity_id"
            ),
            {"nonconformity_id": target.nonconformity_id},
        ).mappings().first()
        if (
            nonconformity is None
            or nonconformity["sample_id"] != lineage["target_sample_id"]
            or nonconformity["status"] == "closed"
        ):
            raise ValueError("Customer dispute nonconformity must be open and concern the disputed report sample")
    if target.capa_action_id is not None:
        capa = connection.execute(
            text("SELECT nonconformity_id FROM capa_actions WHERE id = :capa_action_id"),
            {"capa_action_id": target.capa_action_id},
        ).mappings().first()
        if capa is None or capa["nonconformity_id"] != target.nonconformity_id:
            raise ValueError("Customer dispute CAPA action must belong to the linked nonconformity")


def _guard_ic_opto_report_update(mapper, connection, target):
    allowed = {"status", "technical_reviewed_by", "technical_reviewed_at", "approved_by", "approved_at"}
    changed = {attribute.key for attribute in inspect(target).attrs if attribute.history.has_changes()}
    forbidden = changed - allowed
    if forbidden:
        raise ValueError("ICOptocouplerReport snapshot is immutable; cannot change: " + ", ".join(sorted(forbidden)))


event.listen(ICOptocouplerReport, "before_update", _guard_ic_opto_report_update)
event.listen(LaboratoryOptocouplerReportNotice, "before_insert", _validate_opto_report_notice_insert)
event.listen(LaboratoryOptocouplerReportNoticeFollowUpEvent, "before_insert", _validate_opto_report_notice_follow_up_event_insert)
event.listen(LaboratoryOptocouplerReportNoticeFollowUpEvent, "before_insert", _validate_opto_report_notice_follow_up_sequence_insert)
event.listen(LaboratoryOptocouplerReportDisputeQualityLink, "before_insert", _validate_opto_report_dispute_quality_link_insert)
event.listen(LaboratoryOptocouplerReport, "before_update", _guard_laboratory_opto_report_update)
event.listen(LaboratoryOptocouplerReport, "before_delete", _block_opto_history_delete)
event.listen(LaboratoryOptocouplerDataCorrection, "before_update", _guard_data_correction_update)
event.listen(LaboratoryOptocouplerDataCorrection, "before_delete", _block_opto_history_delete)
for _test_evidence_model in (ICOptocouplerTestRecord, LaboratoryOptocouplerTestRecord):
    event.listen(_test_evidence_model, "before_update", _block_test_record_mutation)
    event.listen(_test_evidence_model, "before_delete", _block_test_record_mutation)

event.listen(ICOptocouplerReport, "before_delete", _block_opto_history_delete)


event.listen(LaboratoryOptocouplerImportBatch, "before_update", _guard_opto_import_batch_update)
event.listen(LaboratoryOptocouplerImportBatch, "before_delete", _block_opto_import_batch_delete)

event.listen(LaboratoryOptocouplerReportArtifact, "before_update", _block_opto_history_mutation)
event.listen(LaboratoryOptocouplerReportArtifact, "before_delete", _block_opto_history_delete)


for _immutable_opto_model in (
    ICOptocouplerRetest,
    LaboratoryOptocouplerReportDelivery,
    LaboratoryOptocouplerReportNotice,
    LaboratoryOptocouplerReportNoticeFollowUpEvent,
    LaboratoryOptocouplerReportDisputeQualityLink,
    LaboratoryOptocouplerRetest,
):
    event.listen(_immutable_opto_model, "before_update", _block_opto_history_mutation)
    event.listen(_immutable_opto_model, "before_delete", _block_opto_history_delete)

event.listen(LaboratoryOptocouplerLegacySnapshotVerification, "before_update", _block_opto_history_mutation)
event.listen(LaboratoryOptocouplerLegacySnapshotVerification, "before_delete", _block_opto_history_delete)

event.listen(LaboratoryOptocouplerLegacyDeliveryArtifact, "before_update", _block_opto_history_mutation)
event.listen(LaboratoryOptocouplerLegacyDeliveryArtifact, "before_delete", _block_opto_history_delete)
