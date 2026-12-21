"""Configurable laboratory report identity and numbering settings."""
from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, SmallInteger, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LaboratoryReportSettings(Base):
    __tablename__ = "laboratory_report_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_laboratory_report_settings_singleton"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1)
    laboratory_name: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    laboratory_address: Mapped[str] = mapped_column(Text, default="", nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    contact_email: Mapped[str] = mapped_column(String(254), default="", nullable=False)
    report_code_prefix: Mapped[str] = mapped_column(String(24), default="LIMS", nullable=False)
    report_code_pattern: Mapped[str] = mapped_column(String(120), default="{prefix}-{YYYY}-{sequence:04d}", nullable=False)
    header_text: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    footer_text: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    signer_name: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    signer_title: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    signer_contact: Mapped[str] = mapped_column(String(254), default="", nullable=False)
    accreditation_mark_placeholder_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class LaboratoryReportCodeCounter(Base):
    __tablename__ = "laboratory_report_code_counters"
    __table_args__ = (CheckConstraint("id = 1", name="ck_laboratory_report_code_counter_singleton"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1)
    next_sequence: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
