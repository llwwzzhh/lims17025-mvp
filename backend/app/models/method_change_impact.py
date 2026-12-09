"""Impact assessment and immutable event history for controlled method revisions."""
from datetime import datetime,timezone
from sqlalchemy import DateTime,ForeignKey,Integer,JSON,String,Text,Index,UniqueConstraint,event,inspect
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base
def utcnow():return datetime.now(timezone.utc)
def _guard_method_change_assessment_update(mapper, connection, target):
 state = inspect(target)
 immutable_fields = (
  "change_code", "method_document_id", "from_version", "to_version",
  "change_summary", "technical_change_details", "impact_evaluation",
  "evidence_references", "affected_template_ids", "affected_task_ids",
  "affected_report_ids", "created_by", "created_at",
 )
 if any(state.attrs[name].history.has_changes() for name in immutable_fields):
  raise ValueError("Method change impact scope, evidence and affected-record snapshot are immutable")
 review_fields = ("proposed_disposition", "review_conclusion", "status", "reviewed_by", "reviewed_at")
 changed = {name for name in review_fields if state.attrs[name].history.has_changes()}
 status_history = state.attrs.status.history
 if (
  changed != set(review_fields)
  or status_history.deleted != ["pending"]
  or len(status_history.added) != 1
  or status_history.added[0] not in {"approved", "rejected"}
 ):
  raise ValueError("Method change impact permits only a complete one-time pending review transition")
 if target.proposed_disposition not in {"no_impact", "revalidation_required", "retest_required", "withdraw_method"}:
  raise ValueError("Method change review requires a supported disposition")
 if not isinstance(target.review_conclusion, str) or not target.review_conclusion.strip():
  raise ValueError("Method change review requires a non-empty conclusion")
 if not target.reviewed_by or not target.reviewed_at or target.reviewed_by == target.created_by:
  raise ValueError("Method change review requires an independent reviewer and timestamp")


def _block_method_change_assessment_delete(mapper, connection, target):
 raise ValueError("Method change impact assessments are controlled evidence and cannot be deleted")


class MethodChangeImpactAssessment(Base):
 __tablename__="method_change_impact_assessments"
 __table_args__=(Index("ix_method_change_assessments_document_versions","method_document_id","from_version","to_version"),UniqueConstraint("method_document_id","from_version","to_version",name="uq_method_change_impact_transition"))
 id:Mapped[int]=mapped_column(Integer,primary_key=True)
 change_code:Mapped[str]=mapped_column(String(80),unique=True,index=True)
 method_document_id:Mapped[int]=mapped_column(ForeignKey("controlled_documents.id",ondelete="RESTRICT"),index=True)
 from_version:Mapped[str]=mapped_column(String(40))
 to_version:Mapped[str]=mapped_column(String(40))
 change_summary:Mapped[str]=mapped_column(Text)
 technical_change_details:Mapped[dict]=mapped_column(JSON,default=dict)
 impact_evaluation:Mapped[str]=mapped_column(Text)
 evidence_references:Mapped[list]=mapped_column(JSON,default=list)
 affected_template_ids:Mapped[list]=mapped_column(JSON,default=list)
 affected_task_ids:Mapped[list]=mapped_column(JSON,default=list)
 affected_report_ids:Mapped[list]=mapped_column(JSON,default=list)
 proposed_disposition:Mapped[str|None]=mapped_column(String(40))
 review_conclusion:Mapped[str|None]=mapped_column(Text)
 status:Mapped[str]=mapped_column(String(24),default="pending",index=True)
 created_by:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
 reviewed_by:Mapped[int|None]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 reviewed_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
class MethodChangeImpactEvent(Base):
 __tablename__="method_change_impact_events"
 id:Mapped[int]=mapped_column(Integer,primary_key=True)
 assessment_id:Mapped[int]=mapped_column(ForeignKey("method_change_impact_assessments.id",ondelete="RESTRICT"),index=True)
 event_type:Mapped[str]=mapped_column(String(40))
 details:Mapped[dict]=mapped_column(JSON,default=dict)
 actor_id:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)


def _block_method_change_event_update(mapper, connection, target):
 raise ValueError("MethodChangeImpactEvent is append-only and cannot be updated")

def _block_method_change_event_delete(mapper, connection, target):
 raise ValueError("MethodChangeImpactEvent is append-only and cannot be deleted")

event.listen(MethodChangeImpactEvent,"before_update",_block_method_change_event_update)
event.listen(MethodChangeImpactEvent,"before_delete",_block_method_change_event_delete)

event.listen(MethodChangeImpactAssessment,"before_update",_guard_method_change_assessment_update)
event.listen(MethodChangeImpactAssessment,"before_delete",_block_method_change_assessment_delete)
