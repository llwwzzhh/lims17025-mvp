"""Method validation and verification evidence under ISO/IEC 17025."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, event, inspect
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base
def utcnow(): return datetime.now(timezone.utc)
def _guard_method_validation_update(mapper, connection, target):
    state = inspect(target)
    immutable_fields = (
        "validation_code", "method_document_id", "method_version",
        "activity_type", "intended_use", "product_family", "test_stage",
        "characteristics", "acceptance_criteria", "protocol_reference",
        "evidence_references", "created_by", "created_at",
    )
    if any(state.attrs[name].history.has_changes() for name in immutable_fields):
        raise ValueError("Method validation protocol and evidence are immutable")

    review_fields = ("status", "conclusion", "reviewed_by", "reviewed_at")
    changed = {name for name in review_fields if state.attrs[name].history.has_changes()}
    status_history = state.attrs.status.history
    if (
        changed != set(review_fields)
        or status_history.deleted != ["draft"]
        or len(status_history.added) != 1
        or status_history.added[0] not in {"approved", "rejected", "needs_action"}
    ):
        raise ValueError("Method validation permits only a complete one-time draft review transition")
    if not isinstance(target.conclusion, str) or not target.conclusion.strip():
        raise ValueError("Method validation review requires a non-empty conclusion")
    if (
        isinstance(target.reviewed_by, bool)
        or not isinstance(target.reviewed_by, int)
        or target.reviewed_by <= 0
        or target.reviewed_at is None
        or target.reviewed_at.tzinfo is None
        or target.reviewed_at.utcoffset() is None
    ):
        raise ValueError("Method validation review requires a positive reviewer ID and timezone-aware timestamp")
    if target.reviewed_by == target.created_by:
        raise ValueError("Method validation author cannot review their own record")

def _block_method_validation_delete(mapper, connection, target):
    raise ValueError("Method validation records are controlled evidence and cannot be deleted")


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


event.listen(MethodValidation, "before_update", _guard_method_validation_update)
event.listen(MethodValidation, "before_delete", _block_method_validation_delete)
