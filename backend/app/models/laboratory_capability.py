"""Approved laboratory testing capability scope for an independent testing laboratory."""
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LaboratoryTestCapability(Base):
    __tablename__ = "laboratory_test_capabilities"

    id: Mapped[int] = mapped_column(primary_key=True)
    capability_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    test_item_code: Mapped[str] = mapped_column(String(80), index=True)
    test_item_name: Mapped[str] = mapped_column(String(200))
    product_family: Mapped[str] = mapped_column(String(120), index=True)
    package_type: Mapped[str | None] = mapped_column(String(120))
    method_document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str] = mapped_column(String(40))
    range_min: Mapped[float | None] = mapped_column(Float)
    range_max: Mapped[float | None] = mapped_column(Float)
    range_unit: Mapped[str | None] = mapped_column(String(40))
    uncertainty_statement: Mapped[str | None] = mapped_column(String(1000))
    test_site: Mapped[str] = mapped_column(String(240))
    accreditation_status: Mapped[str] = mapped_column(String(30), default="non_accredited", index=True)
    accreditation_body: Mapped[str | None] = mapped_column(String(120))
    accreditation_certificate_no: Mapped[str | None] = mapped_column(String(120))
    accreditation_scope_reference: Mapped[str | None] = mapped_column(String(500))
    evidence_reference: Mapped[str | None] = mapped_column(String(500))
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    review_notes: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
