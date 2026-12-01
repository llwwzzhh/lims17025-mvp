"""Impartiality risk records for an independent testing laboratory."""
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LaboratoryImpartialityRisk(Base):
    __tablename__ = "laboratory_impartiality_risks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    risk_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    category: Mapped[str] = mapped_column(String(60), index=True)
    activity_scope: Mapped[str] = mapped_column(String(240))
    risk_source: Mapped[str] = mapped_column(String(240))
    risk_description: Mapped[str] = mapped_column(Text)
    affected_party: Mapped[str | None] = mapped_column(String(240))
    inherent_likelihood: Mapped[int] = mapped_column(Integer)
    inherent_impact: Mapped[int] = mapped_column(Integer)
    existing_controls: Mapped[str] = mapped_column(Text)
    proposed_actions: Mapped[str | None] = mapped_column(Text)
    residual_likelihood: Mapped[int | None] = mapped_column(Integer)
    residual_impact: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="identified", index=True)
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    review_decision: Mapped[str | None] = mapped_column(String(30))
    review_notes: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryConfidentialityRecord(Base):
    __tablename__ = "laboratory_confidentiality_records"
    __table_args__ = (UniqueConstraint("record_code", name="uq_laboratory_confidentiality_record_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_code: Mapped[str] = mapped_column(String(80), index=True)
    record_type: Mapped[str] = mapped_column(String(50), index=True)
    subject_name: Mapped[str] = mapped_column(String(240))
    subject_reference: Mapped[str | None] = mapped_column(String(160))
    information_scope: Mapped[str] = mapped_column(Text)
    purpose_or_legal_basis: Mapped[str | None] = mapped_column(Text)
    evidence_reference: Mapped[str] = mapped_column(String(500))
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
