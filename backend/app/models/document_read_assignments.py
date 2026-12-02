"""Controlled document required-reading assignments and immutable acknowledgements."""
from datetime import datetime,timezone
from sqlalchemy import DateTime,ForeignKey,Integer,String,Text,UniqueConstraint,JSON
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base
def utcnow():return datetime.now(timezone.utc)
class DocumentReadAssignment(Base):
 __tablename__="document_read_assignments"
 __table_args__=(UniqueConstraint("document_version_id","user_id",name="uq_document_read_assignment_version_user"),)
 id:Mapped[int]=mapped_column(Integer,primary_key=True)
 document_version_id:Mapped[int]=mapped_column(ForeignKey("document_versions.id",ondelete="RESTRICT"),index=True)
 user_id:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"),index=True)
 assigned_by:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 due_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
 status:Mapped[str]=mapped_column(String(24),default="assigned",index=True)
 acknowledged_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
 acknowledgement_text:Mapped[str|None]=mapped_column(Text)
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
class DocumentReadAssignmentEvent(Base):
 __tablename__="document_read_assignment_events"
 id:Mapped[int]=mapped_column(Integer,primary_key=True)
 assignment_id:Mapped[int]=mapped_column(ForeignKey("document_read_assignments.id",ondelete="RESTRICT"),index=True)
 event_type:Mapped[str]=mapped_column(String(40))
 details:Mapped[dict]=mapped_column(JSON,default=dict)
 actor_id:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)

from sqlalchemy import event

def _block_document_read_event_mutation(mapper, connection, target):
    raise ValueError("DocumentReadAssignmentEvent is append-only and cannot be updated")

def _block_document_read_event_delete(mapper, connection, target):
    raise ValueError("DocumentReadAssignmentEvent is append-only and cannot be deleted")

event.listen(DocumentReadAssignmentEvent, "before_update", _block_document_read_event_mutation)
event.listen(DocumentReadAssignmentEvent, "before_delete", _block_document_read_event_delete)
