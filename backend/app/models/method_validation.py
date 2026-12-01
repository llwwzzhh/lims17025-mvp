"""Method validation and verification evidence under ISO/IEC 17025."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base
def utcnow(): return datetime.now(timezone.utc)
class MethodValidation(Base):
    __tablename__="method_validations"
    id:Mapped[int]=mapped_column(Integer,primary_key=True)
    validation_code:Mapped[str]=mapped_column(String(80),unique=True,index=True)
    method_document_id:Mapped[int]=mapped_column(ForeignKey("controlled_documents.id",ondelete="RESTRICT"),index=True)
    method_version:Mapped[str]=mapped_column(String(40))
    activity_type:Mapped[str]=mapped_column(String(20))
    intended_use:Mapped[str]=mapped_column(Text)
    product_family:Mapped[str]=mapped_column(String(120),index=True)
    test_stage:Mapped[str]=mapped_column(String(60),index=True)
    characteristics:Mapped[dict]=mapped_column(JSON,default=dict)
    acceptance_criteria:Mapped[dict]=mapped_column(JSON,default=dict)
    protocol_reference:Mapped[str]=mapped_column(String(1000))
    evidence_references:Mapped[list]=mapped_column(JSON,default=list)
    conclusion:Mapped[str|None]=mapped_column(Text)
    status:Mapped[str]=mapped_column(String(24),default="draft",index=True)
    created_by:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
    reviewed_by:Mapped[int|None]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
    reviewed_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
