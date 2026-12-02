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

def _block_audit_finding_link_mutation(mapper, connection, target):
    raise ValueError("AuditFindingNonconformityLink is append-only and cannot be updated")

def _block_audit_finding_link_delete(mapper, connection, target):
    raise ValueError("AuditFindingNonconformityLink is append-only and cannot be deleted")

event.listen(AuditFindingNonconformityLink, "before_update", _block_audit_finding_link_mutation)
event.listen(AuditFindingNonconformityLink, "before_delete", _block_audit_finding_link_delete)
