"""Controlled technical capability scope for an independent testing laboratory."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base

def utcnow() -> datetime:
    return datetime.now(timezone.utc)

class LaboratoryTechnicalScope(Base):
    """Versioned internal register of test capabilities; not an accreditation claim."""
    __tablename__ = "laboratory_technical_scopes"
    __table_args__ = (UniqueConstraint("scope_code", "revision", name="uq_laboratory_scope_code_revision"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope_code: Mapped[str] = mapped_column(String(80), index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    product_family: Mapped[str] = mapped_column(String(120), index=True)
    test_stage: Mapped[str] = mapped_column(String(60), index=True)
    test_item: Mapped[str] = mapped_column(String(160))
    parameter_code: Mapped[str] = mapped_column(String(80), index=True)
    method_document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str] = mapped_column(String(40))
    range_min: Mapped[float | None] = mapped_column(Float)
    range_max: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(40))
    facility: Mapped[str] = mapped_column(String(200))
    measurement_uncertainty: Mapped[str | None] = mapped_column(Text)
    decision_rule: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    change_reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
