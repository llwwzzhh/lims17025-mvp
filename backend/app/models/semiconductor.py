"""Semiconductor IC product, lot, test program and test execution records."""
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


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
