"""Semiconductor IC product, lot, test program and test execution records."""
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, event, inspect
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



def _guard_ic_lot_update(mapper, connection, target):
    from sqlalchemy import text
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    immutable = {
        "lot_number", "product_id", "wafer_lot", "assembly_lot", "wafer_id",
        "sample_stage", "quantity", "received_at", "traceability_data", "created_by",
    }
    if changed & immutable:
        raise ValueError("IC lot identity, quantity and traceability snapshot are immutable")
    status_history = state.attrs.status.history
    if status_history.has_changes():
        previous = status_history.deleted[0] if status_history.deleted else None
        if target.status == "hold":
            required = {"status", "hold_previous_status", "hold_reason", "hold_nc_id", "held_by", "held_at"}
            if changed != required or previous not in {"received", "in_testing", "tested", "released"}:
                raise ValueError("IC lot hold requires a complete controlled hold transition")
            if target.hold_previous_status != previous:
                raise ValueError("IC lot hold must preserve its exact previous status")
            if not isinstance(target.hold_reason, str) or not target.hold_reason.strip():
                raise ValueError("IC lot hold requires a reason")
            _ic_positive_id(target.hold_nc_id, "hold_nc_id")
            _ic_positive_id(target.held_by, "held_by")
            _ic_aware_timestamp(target.held_at, "held_at")
            nc = connection.execute(
                text("SELECT n.status, t.lot_id AS test_lot_id, s.lot_id AS reliability_lot_id FROM nonconformities n LEFT JOIN ic_optocoupler_test_records t ON t.id = n.optocoupler_test_record_id LEFT JOIN ic_reliability_observations o ON o.id = n.reliability_observation_id LEFT JOIN ic_reliability_studies s ON s.id = o.study_id WHERE n.id = :id"),
                {"id": target.hold_nc_id},
            ).mappings().first()
            if nc is None or nc["status"] == "closed" or target.id not in {nc["test_lot_id"], nc["reliability_lot_id"]}:
                raise ValueError("IC lot hold requires an open nonconformity linked to the same lot")
            return
        if previous == "hold" and target.status == target.hold_previous_status:
            required = {"status", "release_reason", "released_by", "released_at"}
            if changed != required:
                raise ValueError("IC lot hold release requires a complete independent release record")
            if not isinstance(target.release_reason, str) or not target.release_reason.strip():
                raise ValueError("IC lot hold release requires a reason")
            _ic_positive_id(target.released_by, "released_by")
            _ic_aware_timestamp(target.released_at, "released_at")
            nc = connection.execute(
                text("SELECT status, created_by, closed_by FROM nonconformities WHERE id = :id"),
                {"id": target.hold_nc_id},
            ).mappings().first()
            if nc is None or nc["status"] != "closed" or nc["closed_by"] is None:
                raise ValueError("IC lot hold cannot be released before its linked nonconformity is closed")
            if target.released_by in {nc["created_by"], nc["closed_by"]}:
                raise ValueError("IC lot release approver must be independent of nonconformity creator and closer")
            return
        if previous == "tested" and target.status == "released":
            required = {"status", "quality_release_reason", "quality_released_by", "quality_released_at"}
            if changed != required:
                raise ValueError("IC lot quality release requires a complete approval record")
            if not isinstance(target.quality_release_reason, str) or not target.quality_release_reason.strip():
                raise ValueError("IC lot quality release requires a reason")
            _ic_positive_id(target.quality_released_by, "quality_released_by")
            _ic_aware_timestamp(target.quality_released_at, "quality_released_at")
            if target.quality_released_by == target.created_by:
                raise ValueError("IC lot creator cannot authorize final quality release")
            return
        if (previous, target.status) in {("received", "in_testing"), ("in_testing", "tested"), ("tested", "in_testing")} and changed == {"status"}:
            return
        raise ValueError("IC lot status transition is not permitted")
    if changed:
        raise ValueError("IC lot control metadata can only change with a valid status transition")


def _guard_ic_product_lifecycle_update(mapper, connection, target):
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    allowed = {"lifecycle_status", "lifecycle_changed_by", "lifecycle_changed_at", "lifecycle_change_reason"}
    if changed - allowed:
        raise ValueError("IC product identity and specification are immutable")
    if changed != allowed:
        raise ValueError("IC product lifecycle transition requires complete actor, timestamp and reason")
    history = state.attrs.lifecycle_status.history
    previous = history.deleted[0] if history.deleted else None
    transitions = {
        "development": {"qualification", "obsolete"},
        "qualification": {"production", "obsolete"},
        "production": {"obsolete"},
        "obsolete": set(),
    }
    if target.lifecycle_status not in transitions.get(previous, set()):
        raise ValueError("IC product lifecycle transition is not permitted")
    _ic_positive_id(target.lifecycle_changed_by, "lifecycle_changed_by")
    if target.lifecycle_changed_by == target.created_by:
        raise ValueError("IC product creator cannot authorize its own lifecycle transition")
    _ic_aware_timestamp(target.lifecycle_changed_at, "lifecycle_changed_at")
    if not isinstance(target.lifecycle_change_reason, str) or not target.lifecycle_change_reason.strip():
        raise ValueError("IC product lifecycle transition requires a reason")


def _validate_ic_product_lifecycle_event_insert(mapper, connection, target):
    from sqlalchemy import text
    _ic_positive_id(target.product_id, "product_id")
    _ic_positive_id(target.actor_user_id, "actor_user_id")
    if not isinstance(target.reason, str) or not target.reason.strip():
        raise ValueError("IC product lifecycle event requires a reason")
    target.reason = target.reason.strip()
    _ic_aware_timestamp(target.created_at, "created_at")
    allowed = {
        "development": {"qualification", "obsolete"},
        "qualification": {"production", "obsolete"},
        "production": {"obsolete"},
    }
    if target.new_status not in allowed.get(target.previous_status, set()):
        raise ValueError("IC product lifecycle event transition is not permitted")
    product = connection.execute(
        text("SELECT lifecycle_status, lifecycle_changed_by, lifecycle_changed_at, lifecycle_change_reason FROM ic_products WHERE id = :id"),
        {"id": target.product_id},
    ).mappings().first()
    if product is None or product["lifecycle_status"] != target.new_status:
        raise ValueError("IC product lifecycle event must match the persisted product status")
    if product["lifecycle_changed_by"] != target.actor_user_id or product["lifecycle_changed_at"] != target.created_at:
        raise ValueError("IC product lifecycle event actor and timestamp must match the product")
    if product["lifecycle_change_reason"] != target.reason:
        raise ValueError("IC product lifecycle event reason must match the product")


def _guard_ic_test_program_update(mapper, connection, target):
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    immutable = {
        "program_code", "product_id", "revision", "test_stage",
        "method_document_id", "method_version", "test_conditions",
        "test_limits", "created_by", "created_at",
    }
    if changed & immutable:
        raise ValueError("IC test program controlled revision content is immutable")
    if changed != {"status", "activated_by", "activated_at"}:
        raise ValueError("IC test program activation requires a complete one-time approval")
    history = state.attrs.status.history
    previous = history.deleted[0] if history.deleted else None
    if previous != "draft" or target.status != "active":
        raise ValueError("IC test program permits only draft -> active")
    _ic_positive_id(target.activated_by, "activated_by")
    if target.activated_by == target.created_by:
        raise ValueError("IC test program creator cannot activate their own revision")
    _ic_aware_timestamp(target.activated_at, "activated_at")
    from sqlalchemy import text
    method = connection.execute(
        text("SELECT d.status, d.current_version, v.status AS version_status, v.created_by AS version_created_by, v.approved_by, v.approved_at FROM controlled_documents d LEFT JOIN document_versions v ON v.document_id = d.id AND v.version = :version WHERE d.id = :document_id"),
        {"document_id": target.method_document_id, "version": target.method_version},
    ).mappings().first()
    if (
        method is None or method["status"] != "active"
        or method["current_version"] != target.method_version
        or method["version_status"] != "approved"
        or method["approved_by"] is None or method["approved_at"] is None
        or method["approved_by"] == method["version_created_by"]
        or method["approved_by"] == target.activated_by
    ):
        raise ValueError("IC test program requires a current controlled method version with separate independent approval")


def _guard_ic_test_run_update(mapper, connection, target):
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    immutable = {
        "run_number", "lot_id", "program_id", "tester_equipment_id",
        "handler_or_prober_id", "loadboard_or_probecard_id", "temperature_c",
        "supply_voltage_v", "notes", "created_at",
    }
    if changed & immutable:
        raise ValueError("IC test run identity and execution conditions are immutable")
    status_history = state.attrs.status.history
    if status_history.has_changes():
        previous = status_history.deleted[0] if status_history.deleted else None
        if previous == "planned" and target.status == "in_progress":
            if changed not in ({"status", "started_at"}, {"status", "operator_user_id", "started_at"}):
                raise ValueError("Starting an IC test run requires operator and start timestamp")
            _ic_positive_id(target.operator_user_id, "operator_user_id")
            _ic_aware_timestamp(target.started_at, "started_at")
            if target.completed_at is not None:
                raise ValueError("An IC test run cannot have a completion time when started")
            return
        if previous == "in_progress" and target.status == "completed":
            if changed != {"status", "completed_at", "yield_percent"}:
                raise ValueError("Completing an IC test run requires completion time and calculated yield")
            _ic_aware_timestamp(target.completed_at, "completed_at")
            if target.started_at is None or type(target.tested_quantity) is not int or target.tested_quantity <= 0:
                raise ValueError("Completed IC test run requires a start time and at least one unit result")
            if target.pass_quantity + target.fail_quantity > target.tested_quantity:
                raise ValueError("IC test run counters are inconsistent")
            expected = round(target.pass_quantity * 100.0 / target.tested_quantity, 4)
            if isinstance(target.yield_percent, bool) or not isinstance(target.yield_percent, (int, float)) or target.yield_percent != expected:
                raise ValueError("IC test run yield must match its recorded unit results")
            return
        raise ValueError("IC test run permits only planned -> in_progress -> completed")
    counter_fields = {"tested_quantity", "pass_quantity", "fail_quantity"}
    allowed_counter_changes = {
        frozenset({"tested_quantity"}),
        frozenset({"tested_quantity", "pass_quantity"}),
        frozenset({"tested_quantity", "fail_quantity"}),
    }
    if frozenset(changed) not in allowed_counter_changes:
        raise ValueError("IC test run updates must record exactly one unit result or a lifecycle transition")
    old = {}
    new = {}
    for field in counter_fields:
        history = state.attrs[field].history
        if history.has_changes():
            if len(history.deleted) != 1 or len(history.added) != 1:
                raise ValueError("IC test run counters require complete atomic increments")
            old[field] = history.deleted[0]
            new[field] = history.added[0]
        else:
            old[field] = getattr(target, field)
            new[field] = getattr(target, field)
        if type(new[field]) is not int or new[field] < old[field]:
            raise ValueError("IC test run counters must be non-negative monotonic integers")
    if target.status != "in_progress" or new["tested_quantity"] - old["tested_quantity"] != 1:
        raise ValueError("Only an in-progress run may record one new unit result")
    pass_delta = new["pass_quantity"] - old["pass_quantity"]
    fail_delta = new["fail_quantity"] - old["fail_quantity"]
    if (pass_delta, fail_delta) not in {(1, 0), (0, 1), (0, 0)}:
        raise ValueError("IC test run pass/fail counters must correspond to one unit result")


def _block_ic_history_delete(mapper, connection, target):
    raise ValueError(f"{type(target).__name__} history cannot be deleted")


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


event.listen(ICProduct, "before_update", _guard_ic_product_lifecycle_update)
event.listen(ICProduct, "before_delete", _block_ic_history_delete)
event.listen(ICProductLifecycleEvent, "before_insert", _validate_ic_product_lifecycle_event_insert)
event.listen(ICProductLifecycleEvent, "before_update", _block_ic_history_delete)
event.listen(ICProductLifecycleEvent, "before_delete", _block_ic_history_delete)
event.listen(ICTestProgram, "before_update", _guard_ic_test_program_update)
event.listen(ICTestProgram, "before_delete", _block_ic_history_delete)
event.listen(ICTestRun, "before_update", _guard_ic_test_run_update)
event.listen(ICTestRun, "before_delete", _block_ic_history_delete)
event.listen(ICTestResult, "before_update", _block_ic_history_delete)
event.listen(ICTestResult, "before_delete", _block_ic_history_delete)


event.listen(ICLot, "before_update", _guard_ic_lot_update)
event.listen(ICLot, "before_delete", _block_ic_history_delete)
