"""Impact assessment and immutable event history for controlled method revisions."""
from datetime import datetime,timezone
from sqlalchemy import DateTime,ForeignKey,Integer,JSON,String,Text,Index,UniqueConstraint,event,inspect
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base
def utcnow():return datetime.now(timezone.utc)
def _method_change_positive_id(value, field_name):
 if type(value) is not int or value <= 0:
  raise ValueError(f"{field_name} must be a positive integer")


def _method_change_aware_timestamp(value, field_name):
 if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
  raise ValueError(f"{field_name} must be timezone-aware")


def _validate_method_change_assessment_insert(mapper, connection, target):
 from math import isfinite
 _method_change_positive_id(target.method_document_id, "method_document_id")
 _method_change_positive_id(target.created_by, "created_by")
 for name in ("change_code", "from_version", "to_version", "change_summary", "impact_evaluation"):
  value = getattr(target, name, None)
  if not isinstance(value, str) or not value.strip():
   raise ValueError(f"{name} cannot be blank")
  setattr(target, name, value.strip())
 if target.from_version == target.to_version:
  raise ValueError("Method change must identify distinct source and target versions")
 if target.status != "pending":
  raise ValueError("Method change impact assessment must start pending")
 if any(getattr(target, name, None) is not None for name in ("proposed_disposition", "review_conclusion", "reviewed_by", "reviewed_at")):
  raise ValueError("New method change assessment cannot contain review provenance")
 if not isinstance(target.technical_change_details, dict) or not target.technical_change_details:
  raise ValueError("Method change requires structured technical change details")
 if not isinstance(target.evidence_references, list) or not target.evidence_references:
  raise ValueError("Method change requires traceable evidence references")
 normalized = []
 for ref in target.evidence_references:
  if not isinstance(ref, str) or not ref.strip():
   raise ValueError("Method change evidence references cannot be blank")
  normalized.append(ref.strip().casefold())
 if len(normalized) != len(set(normalized)):
  raise ValueError("Method change evidence references must be unique")
 for field_name in ("affected_template_ids", "affected_task_ids", "affected_report_ids"):
  values = getattr(target, field_name, None)
  if not isinstance(values, list):
   raise ValueError(f"{field_name} must be a list")
  if any(type(value) is not int or value <= 0 for value in values):
   raise ValueError(f"{field_name} must contain positive integer IDs")
  if len(values) != len(set(values)):
   raise ValueError(f"{field_name} must not contain duplicate IDs")
 target.created_at = target.created_at or utcnow()
 _method_change_aware_timestamp(target.created_at, "created_at")


def _validate_method_change_event_insert(mapper, connection, target):
 from sqlalchemy import text
 _method_change_positive_id(target.assessment_id, "assessment_id")
 _method_change_positive_id(target.actor_id, "actor_id")
 if target.event_type not in {"impact_assessment_created", "impact_assessment_reviewed", "impact_assessment_applied"}:
  raise ValueError("Unsupported method change event type")
 if not isinstance(target.details, dict) or not target.details:
  raise ValueError("Method change event requires traceable details")
 target.created_at = target.created_at or utcnow()
 _method_change_aware_timestamp(target.created_at, "created_at")
 parent = connection.execute(
  text("SELECT status, created_by, reviewed_by, proposed_disposition, from_version, to_version FROM method_change_impact_assessments WHERE id = :id"),
  {"id": target.assessment_id},
 ).mappings().first()
 if parent is None:
  raise ValueError("Method change event requires an existing assessment")
 if target.event_type == "impact_assessment_created":
  if target.actor_id != parent["created_by"] or target.details.get("from_version") != parent["from_version"] or target.details.get("to_version") != parent["to_version"]:
   raise ValueError("Method change creation event must match the assessment creator and versions")
 elif target.event_type == "impact_assessment_reviewed":
  if parent["status"] not in {"approved", "rejected"} or target.actor_id != parent["reviewed_by"]:
   raise ValueError("Method change review event must match the persisted independent reviewer")
  if target.details.get("disposition") != parent["proposed_disposition"]:
   raise ValueError("Method change review event disposition must match the assessment")
 elif target.event_type == "impact_assessment_applied":
  if parent["status"] != "approved" or target.details.get("applied_by") != target.actor_id:
   raise ValueError("Only an approved method change assessment can be applied by the recorded actor")
  if target.details.get("disposition") != parent["proposed_disposition"]:
   raise ValueError("Applied method change event disposition must match the assessment")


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
 if type(target.reviewed_by) is not int or target.reviewed_by <= 0 or target.reviewed_at is None or target.reviewed_by == target.created_by:
  raise ValueError("Method change review requires an independent reviewer and timestamp")
 _method_change_aware_timestamp(target.reviewed_at, "reviewed_at")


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

event.listen(MethodChangeImpactEvent,"before_insert",_validate_method_change_event_insert)
event.listen(MethodChangeImpactEvent,"before_update",_block_method_change_event_update)
event.listen(MethodChangeImpactEvent,"before_delete",_block_method_change_event_delete)

event.listen(MethodChangeImpactAssessment,"before_insert",_validate_method_change_assessment_insert)
event.listen(MethodChangeImpactAssessment,"before_update",_guard_method_change_assessment_update)
event.listen(MethodChangeImpactAssessment,"before_delete",_block_method_change_assessment_delete)
