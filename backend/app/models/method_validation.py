"""Method validation and verification evidence under ISO/IEC 17025."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, event, inspect
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base
def utcnow(): return datetime.now(timezone.utc)
def _validate_method_validation_insert(mapper, connection, target):
    for field_name in ("method_document_id", "created_by"):
        value = getattr(target, field_name, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field_name} must be a positive integer")
    for field_name in (
        "validation_code", "method_version", "intended_use", "product_family",
        "test_stage", "protocol_reference",
    ):
        value = getattr(target, field_name, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} cannot be blank")
    if target.activity_type not in {"validation", "verification"}:
        raise ValueError("Invalid method validation activity_type")
    if target.test_stage not in {"final", "reliability", "fa", "electrical", "package", "other"}:
        raise ValueError("Invalid method validation test_stage")
    if target.status != "draft":
        raise ValueError("Method validation must start in draft status")
    if any((target.conclusion, target.reviewed_by, target.reviewed_at)):
        raise ValueError("New method validation cannot contain review provenance")
    if not isinstance(target.characteristics, dict) or not target.characteristics:
        raise ValueError("Method validation requires characteristics")
    if not isinstance(target.acceptance_criteria, dict) or set(target.acceptance_criteria) != set(target.characteristics):
        raise ValueError("Acceptance criteria must cover exactly the defined characteristics")
    for name, value in target.characteristics.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(value, str) or not value.strip():
            raise ValueError("Method validation characteristics must have non-empty names and definitions")
    for name, value in target.acceptance_criteria.items():
        if not isinstance(name, str) or not name.strip() or not isinstance(value, str) or not value.strip():
            raise ValueError("Method validation acceptance criteria must be non-empty")
    refs = target.evidence_references
    if not isinstance(refs, list) or not refs:
        raise ValueError("Method validation requires evidence references")
    normalized = []
    for reference in refs:
        if not isinstance(reference, str) or not reference.strip():
            raise ValueError("Method validation evidence references cannot be blank")
        normalized.append(reference.strip().casefold())
    if len(normalized) != len(set(normalized)):
        raise ValueError("Method validation evidence references must be unique")
    target.created_at = target.created_at or utcnow()
    if target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("created_at must be timezone-aware")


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


event.listen(MethodValidation, "before_insert", _validate_method_validation_insert)\nevent.listen(MethodValidation, "before_update", _guard_method_validation_update)
event.listen(MethodValidation, "before_delete", _block_method_validation_delete)
