"""Semiconductor IC product, lot, test program and test execution records."""
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)



def _ic_positive_id(value, field_name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")


def _ic_aware_timestamp(value, field_name):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


def _validate_ic_product_insert(mapper, connection, target):
    _ic_positive_id(target.created_by, "created_by")
    for field in ("product_code", "product_name", "device_family"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    target.lifecycle_status = target.lifecycle_status or "development"
    if target.lifecycle_status != "development":
        raise ValueError("New IC products must start in development lifecycle")
    if target.wafer_size_mm is not None and (type(target.wafer_size_mm) is not int or target.wafer_size_mm <= 0):
        raise ValueError("wafer_size_mm must be a positive integer")
    for field in ("process_node", "package_type", "datasheet_revision", "description"):
        value = getattr(target, field, None)
        if value is not None:
            setattr(target, field, value.strip() or None)
    if any(getattr(target, field, None) is not None for field in ("lifecycle_changed_by", "lifecycle_changed_at", "lifecycle_change_reason")):
        raise ValueError("New IC product cannot contain lifecycle transition provenance")
    target.created_at = target.created_at or utcnow()
    _ic_aware_timestamp(target.created_at, "created_at")


def _validate_ic_lot_insert(mapper, connection, target):
    from sqlalchemy import text
    _ic_positive_id(target.product_id, "product_id")
    _ic_positive_id(target.created_by, "created_by")
    if not isinstance(target.lot_number, str) or not target.lot_number.strip():
        raise ValueError("lot_number cannot be blank")
    target.lot_number = target.lot_number.strip()
    if target.sample_stage not in {"wafer", "package", "engineering_sample", "production_sample"}:
        raise ValueError("Invalid IC lot sample_stage")
    if type(target.quantity) is not int or target.quantity <= 0:
        raise ValueError("IC lot quantity must be a positive integer")
    if not isinstance(target.traceability_data, dict):
        raise ValueError("IC lot traceability_data must be an object")
    target.status = target.status or "received"
    if target.status != "received":
        raise ValueError("New IC lots must start in received status")
    if any(getattr(target, field, None) is not None for field in (
        "hold_previous_status", "hold_reason", "hold_nc_id", "held_by", "held_at",
        "release_reason", "released_by", "released_at", "quality_release_reason",
        "quality_released_by", "quality_released_at",
    )):
        raise ValueError("New IC lot cannot contain hold or release provenance")
    target.received_at = target.received_at or utcnow()
    _ic_aware_timestamp(target.received_at, "received_at")
    product = connection.execute(
        text("SELECT lifecycle_status FROM ic_products WHERE id = :id"),
        {"id": target.product_id},
    ).mappings().first()
    if product is None:
        raise ValueError("IC lot requires an existing product")


def _validate_ic_test_program_insert(mapper, connection, target):
    _ic_positive_id(target.product_id, "product_id")
    _ic_positive_id(target.method_document_id, "method_document_id")
    _ic_positive_id(target.created_by, "created_by")
    for field in ("program_code", "revision", "method_version"):
        value = getattr(target, field, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be blank")
        setattr(target, field, value.strip())
    if target.test_stage not in {"wafer_sort", "final_test", "system_level", "reliability", "characterization", "electrical", "package", "other"}:
        raise ValueError("Invalid IC test program test_stage")
    if not isinstance(target.test_conditions, dict) or not isinstance(target.test_limits, dict) or not target.test_limits:
        raise ValueError("IC test program requires object conditions and non-empty test limits")
    target.status = target.status or "draft"
    if target.status != "draft" or target.activated_by is not None or target.activated_at is not None:
        raise ValueError("New IC test program must start as an unactivated draft")
    target.created_at = target.created_at or utcnow()
    _ic_aware_timestamp(target.created_at, "created_at")


def _validate_ic_test_run_insert(mapper, connection, target):
    import math
    from sqlalchemy import text
    for field in ("lot_id", "program_id", "operator_user_id"):
        _ic_positive_id(getattr(target, field, None), field)
    for field in ("tester_equipment_id", "handler_or_prober_id", "loadboard_or_probecard_id"):
        value = getattr(target, field, None)
        if value is not None:
            _ic_positive_id(value, field)
    if not isinstance(target.run_number, str) or not target.run_number.strip():
        raise ValueError("run_number cannot be blank")
    target.run_number = target.run_number.strip()
    for field in ("temperature_c", "supply_voltage_v"):
        value = getattr(target, field, None)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
            raise ValueError(f"{field} must be a finite number")
    target.status = target.status or "planned"
    if target.status != "planned" or target.started_at is not None or target.completed_at is not None:
        raise ValueError("New IC test runs must start planned without execution timestamps")
    for field in ("tested_quantity", "pass_quantity", "fail_quantity"):
        value = getattr(target, field, None)
        if value is None:
            setattr(target, field, 0)
        elif type(value) is not int or value < 0:
            raise ValueError(f"{field} must be a non-negative integer")
    if target.tested_quantity != 0 or target.pass_quantity != 0 or target.fail_quantity != 0:
        raise ValueError("New IC test runs must start with zero result counters")
    if target.yield_percent is not None:
        raise ValueError("New IC test runs cannot contain a calculated yield")
    target.created_at = target.created_at or utcnow()
    _ic_aware_timestamp(target.created_at, "created_at")
    rows = connection.execute(
        text("SELECT l.product_id AS lot_product_id, l.status AS lot_status, p.product_id AS program_product_id, p.status AS program_status FROM ic_lots l JOIN ic_test_programs p ON p.id = :program_id WHERE l.id = :lot_id"),
        {"lot_id": target.lot_id, "program_id": target.program_id},
    ).mappings().first()
    if rows is None or rows["lot_product_id"] != rows["program_product_id"]:
        raise ValueError("IC test run lot and program must belong to the same product")
    if rows["lot_status"] not in {"received", "in_testing", "tested"} or rows["program_status"] != "active":
        raise ValueError("IC test run requires an eligible lot and active test program")


def _validate_ic_test_result_insert(mapper, connection, target):
    from sqlalchemy import text
    _ic_positive_id(target.test_run_id, "test_run_id")
    if not isinstance(target.unit_identifier, str) or not target.unit_identifier.strip():
        raise ValueError("unit_identifier cannot be blank")
    target.unit_identifier = target.unit_identifier.strip()
    if target.overall_result not in {"pass", "fail", "invalid", "retest"}:
        raise ValueError("Invalid IC unit result")
    if not isinstance(target.measurements, dict):
        raise ValueError("IC test result measurements must be an object")
    for field in ("site_number", "x_coordinate", "y_coordinate"):
        value = getattr(target, field, None)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError(f"{field} must be a non-negative integer")
    if target.bin_code is not None:
        if not isinstance(target.bin_code, str):
            raise ValueError("bin_code must be text")
        target.bin_code = target.bin_code.strip() or None
    target.recorded_at = target.recorded_at or utcnow()
    _ic_aware_timestamp(target.recorded_at, "recorded_at")
    run = connection.execute(
        text("SELECT status, lot_id FROM ic_test_runs WHERE id = :id"),
        {"id": target.test_run_id},
    ).mappings().first()
    if run is None or run["status"] != "in_progress":
        raise ValueError("IC test result requires an in-progress test run")
    lot = connection.execute(
        text("SELECT status FROM ic_lots WHERE id = :id"),
        {"id": run["lot_id"]},
    ).mappings().first()
    if lot is None or lot["status"] == "hold":
        raise ValueError("IC test result cannot be recorded for a missing or held lot")


class ICProduct(Base):
    __tablename__ = "ic_products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    product_name: Mapped[str] = mapped_column(String(200), index=True)
    device_family: Mapped[str] = mapped_column(String(100), index=True)
    process_node: Mapped[str | None] = mapped_column(String(60))
    wafer_size_mm: Mapped[int | None] = mapped_column(Integer)
    package_type: Mapped[str | None] = mapped_column(String(100))
    datasheet_revision: Mapped[str | None] = mapped_column(String(40))
    lifecycle_status: Mapped[str] = mapped_column(String(30), default="development", index=True)
    lifecycle_changed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    lifecycle_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lifecycle_change_reason: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICProductLifecycleEvent(Base):
    __tablename__ = "ic_product_lifecycle_events"
    __table_args__ = (
        UniqueConstraint("product_id", "previous_status", "new_status", name="uq_ic_product_lifecycle_transition"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id", ondelete="RESTRICT"), index=True)
    previous_status: Mapped[str] = mapped_column(String(30))
    new_status: Mapped[str] = mapped_column(String(30))
    reason: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ICLot(Base):
    __tablename__ = "ic_lots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lot_number: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    wafer_lot: Mapped[str | None] = mapped_column(String(100), index=True)
    assembly_lot: Mapped[str | None] = mapped_column(String(100), index=True)
    wafer_id: Mapped[str | None] = mapped_column(String(100))
    sample_stage: Mapped[str] = mapped_column(String(30), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(30), default="received", index=True)
    traceability_data: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    hold_previous_status: Mapped[str | None] = mapped_column(String(30))
    hold_reason: Mapped[str | None] = mapped_column(Text)
    hold_nc_id: Mapped[int | None] = mapped_column(ForeignKey("nonconformities.id"), index=True)
    held_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    held_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_reason: Mapped[str | None] = mapped_column(Text)
    released_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    quality_release_reason: Mapped[str | None] = mapped_column(Text)
    quality_released_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    quality_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))


class ICTestProgram(Base):
    __tablename__ = "ic_test_programs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    program_code: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("ic_products.id"), index=True)
    revision: Mapped[str] = mapped_column(String(40))
    test_stage: Mapped[str] = mapped_column(String(30), index=True)
    method_document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str] = mapped_column(String(40))
    test_conditions: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    test_limits: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    activated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICTestRun(Base):
    __tablename__ = "ic_test_runs"
    __table_args__ = (
        CheckConstraint(
            "tested_quantity >= 0 AND pass_quantity >= 0 AND fail_quantity >= 0 AND pass_quantity + fail_quantity <= tested_quantity",
            name="ck_ic_test_run_counts_nonnegative",
        ),
        CheckConstraint(
            "yield_percent IS NULL OR (yield_percent >= 0 AND yield_percent <= 100)",
            name="ck_ic_test_run_yield_finite_range",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_number: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("ic_lots.id"), index=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("ic_test_programs.id"), index=True)
    tester_equipment_id: Mapped[int | None] = mapped_column(ForeignKey("equipment.id"))
    handler_or_prober_id: Mapped[int | None] = mapped_column(ForeignKey("equipment.id"))
    loadboard_or_probecard_id: Mapped[int | None] = mapped_column(ForeignKey("equipment.id"))
    temperature_c: Mapped[float | None] = mapped_column()
    supply_voltage_v: Mapped[float | None] = mapped_column()
    operator_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tested_quantity: Mapped[int] = mapped_column(Integer, default=0)
    pass_quantity: Mapped[int] = mapped_column(Integer, default=0)
    fail_quantity: Mapped[int] = mapped_column(Integer, default=0)
    yield_percent: Mapped[float | None] = mapped_column()
    raw_data_reference: Mapped[str | None] = mapped_column(String(500))
    raw_data_sha256: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(30), default="planned", index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ICTestResult(Base):
    __tablename__ = "ic_test_results"
    __table_args__ = (
        UniqueConstraint("test_run_id", "unit_identifier", name="uq_ic_test_result_run_unit"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    test_run_id: Mapped[int] = mapped_column(ForeignKey("ic_test_runs.id", ondelete="CASCADE"), index=True)
    unit_identifier: Mapped[str] = mapped_column(String(120), index=True)
    site_number: Mapped[int | None] = mapped_column(Integer)
    x_coordinate: Mapped[int | None] = mapped_column(Integer)
    y_coordinate: Mapped[int | None] = mapped_column(Integer)
    bin_code: Mapped[str | None] = mapped_column(String(40), index=True)
    overall_result: Mapped[str] = mapped_column(String(20), index=True)
    measurements: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


event.listen(ICProduct, "before_insert", _validate_ic_product_insert)
event.listen(ICLot, "before_insert", _validate_ic_lot_insert)
event.listen(ICTestProgram, "before_insert", _validate_ic_test_program_insert)
event.listen(ICTestRun, "before_insert", _validate_ic_test_run_insert)
event.listen(ICTestResult, "before_insert", _validate_ic_test_result_insert)
