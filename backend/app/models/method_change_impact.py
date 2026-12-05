"""Impact assessment and immutable event history for controlled method revisions."""
from datetime import datetime,timezone
from sqlalchemy import DateTime,ForeignKey,Integer,JSON,String,Text,Index,UniqueConstraint,event
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base
def utcnow():return datetime.now(timezone.utc)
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
