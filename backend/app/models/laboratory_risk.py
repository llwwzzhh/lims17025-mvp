"""Laboratory-wide risks and opportunities under ISO/IEC 17025."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base

def utcnow():
    return datetime.now(timezone.utc)

class LaboratoryRiskOpportunity(Base):
    __tablename__ = "laboratory_risk_opportunities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    record_type: Mapped[str] = mapped_column(String(20), index=True)
    process_area: Mapped[str] = mapped_column(String(100), index=True)
    source: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(Text)
    potential_effect: Mapped[str] = mapped_column(Text)
    likelihood: Mapped[int] = mapped_column(Integer)
    impact: Mapped[int] = mapped_column(Integer)
    existing_controls: Mapped[str] = mapped_column(Text)
    planned_action: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="identified", index=True)
    residual_likelihood: Mapped[int | None] = mapped_column(Integer)
    residual_impact: Mapped[int | None] = mapped_column(Integer)
    effectiveness_evidence: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
