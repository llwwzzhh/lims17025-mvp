"""Traceable conversion of internal audit nonconformity findings into CAPA records."""
from datetime import datetime,timezone
from sqlalchemy import DateTime,ForeignKey,Integer,String,UniqueConstraint,event
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base
def utcnow():return datetime.now(timezone.utc)
class AuditFindingNonconformityLink(Base):
 __tablename__="audit_finding_nonconformity_links"
 __table_args__=(UniqueConstraint("audit_id","finding_code",name="uq_audit_finding_nc_link"),UniqueConstraint("nonconformity_id",name="uq_audit_finding_nc_nonconformity"))
 id:Mapped[int]=mapped_column(Integer,primary_key=True)
 audit_id:Mapped[int]=mapped_column(ForeignKey("internal_audits.id",ondelete="RESTRICT"),index=True)
 finding_code:Mapped[str]=mapped_column(String(80))
 nonconformity_id:Mapped[int]=mapped_column(ForeignKey("nonconformities.id",ondelete="RESTRICT"),index=True)
 linked_by:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 linked_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)

def _validate_audit_finding_link_insert(mapper, connection, target):
    from sqlalchemy import text

    for field_name in ("audit_id", "nonconformity_id", "linked_by"):
        value = getattr(target, field_name, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{field_name} must be a positive integer")
    if not isinstance(target.finding_code, str) or not target.finding_code.strip():
        raise ValueError("finding_code cannot be blank")
    target.finding_code = target.finding_code.strip()
    target.linked_at = target.linked_at or utcnow()
    if target.linked_at.tzinfo is None or target.linked_at.utcoffset() is None:
        raise ValueError("linked_at must be timezone-aware")

    audit = connection.execute(
        text("SELECT status, findings FROM internal_audits WHERE id = :audit_id"),
        {"audit_id": target.audit_id},
    ).mappings().first()
    if audit is None or audit["status"] not in {"completed", "approved"}:
        raise ValueError("Finding link requires a completed internal audit")
    findings = audit["findings"] or []
    match = next(
        (item for item in findings
         if isinstance(item, dict)
         and isinstance(item.get("finding_code"), str)
         and item["finding_code"].strip() == target.finding_code),
        None,
    )
    if match is None or match.get("classification") not in {"minor_nc", "major_nc"}:
        raise ValueError("Finding link must reference an exact qualifying audit finding")

    nc = connection.execute(
        text("SELECT source, created_by FROM nonconformities WHERE id = :nc_id"),
        {"nc_id": target.nonconformity_id},
    ).mappings().first()
    if nc is None or nc["source"] != "internal_audit":
        raise ValueError("Finding link requires an internal-audit nonconformity")
    if nc["created_by"] != target.linked_by:
        raise ValueError("Finding link actor must match nonconformity creator")


def _block_audit_finding_link_mutation(mapper, connection, target):
    raise ValueError("AuditFindingNonconformityLink is append-only and cannot be updated")

def _block_audit_finding_link_delete(mapper, connection, target):
    raise ValueError("AuditFindingNonconformityLink is append-only and cannot be deleted")

event.listen(AuditFindingNonconformityLink, "before_insert", _validate_audit_finding_link_insert)\nevent.listen(AuditFindingNonconformityLink, "before_update", _block_audit_finding_link_mutation)
event.listen(AuditFindingNonconformityLink, "before_delete", _block_audit_finding_link_delete)
