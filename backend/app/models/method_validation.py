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
    changed = {name for name in ("status", "conclusion", "reviewed_by", "reviewed_at") if state.attrs[name].history.has_changes()}
    if not changed:
        return
    if target.status not in {"approved", "rejected", "needs_action"}:
        raise ValueError("Method validation permits only a one-time draft review transition")
    if state.attrs.status.history.deleted and state.attrs.status.history.deleted[0] != "draft":
        raise ValueError("Method validation review transition must start from draft")
    if not target.conclusion or not target.reviewed_by or not target.reviewed_at:
        raise ValueError("Method validation review requires conclusion, reviewer and timestamp")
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
