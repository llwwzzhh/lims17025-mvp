"""Change-control impact review for revisions of controlled laboratory test methods."""
from datetime import datetime,timezone
from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy import func,select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import ControlledDocument,DocumentVersion,TestTask,TestTemplate
from app.models.quality import Report
from app.models.identity import User
from app.models.method_validation import MethodValidation
from app.models.method_change_impact import MethodChangeImpactAssessment,MethodChangeImpactEvent
from app.schemas_method_change_impact import MethodChangeImpactCreate,MethodChangeImpactReview,MethodChangeImpactView
router=APIRouter(prefix="/api/method-change-impacts",tags=["controlled method change control"])

async def _load_complete_register_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read the complete register in bounded database batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)


def _locked_method_change_templates_query(document_id: int, from_version: str):
 return select(TestTemplate).where(
  TestTemplate.method_document_id==document_id,
  TestTemplate.method_version==from_version,
 ).order_by(TestTemplate.id).with_for_update()


def _locked_method_change_tasks_query(template_ids: list[int]):
 return select(TestTask).where(
  TestTask.template_id.in_(template_ids)
 ).order_by(TestTask.id).with_for_update()


def _locked_method_change_reports_query(task_ids: list[int]):
 return select(Report).where(
  Report.task_id.in_(task_ids)
 ).order_by(Report.id).with_for_update()

def _method_change_impact_audit_snapshot(item: MethodChangeImpactAssessment) -> dict:
 return {
  "assessment_id":item.id,
  "change_code":item.change_code,
  "method_document_id":item.method_document_id,
  "from_version":item.from_version,
  "to_version":item.to_version,
  "affected_template_ids":list(item.affected_template_ids or []),
  "affected_task_ids":list(item.affected_task_ids or []),
  "affected_report_ids":list(item.affected_report_ids or []),
  "impact_evaluation":item.impact_evaluation,
  "evidence_references":list(item.evidence_references or []),
 }

def _validate_method_change_impact_snapshot(
 *, recorded_template_ids: list[int], current_template_ids: list[int],
 recorded_task_ids: list[int], current_task_ids: list[int],
 recorded_report_ids: list[int], current_report_ids: list[int],
) -> None:
 if sorted(recorded_template_ids) != sorted(current_template_ids):
  raise HTTPException(409, "Affected method templates changed after assessment creation; reassess the method change")
 if sorted(recorded_task_ids) != sorted(current_task_ids):
  raise HTTPException(409, "Affected test tasks changed after assessment creation; reassess the method change")
 if sorted(recorded_report_ids) != sorted(current_report_ids):
  raise HTTPException(409, "Affected reports changed after assessment creation; reassess the method change")

@router.post("",response_model=MethodChangeImpactView,status_code=201)
async def create_change_impact(payload:MethodChangeImpactCreate,actor:Annotated[User,Depends(require_permission("laboratory.methods.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
 doc=await db.scalar(select(ControlledDocument).where(ControlledDocument.id==payload.method_document_id).with_for_update())
 if doc is None or doc.status!="active" or doc.current_version!=payload.to_version:raise HTTPException(409,"New method version must be the current active controlled document version")
 new_version=await db.scalar(select(DocumentVersion).where(DocumentVersion.document_id==doc.id,DocumentVersion.version==payload.to_version).with_for_update())
 if new_version is None or new_version.status!="approved":raise HTTPException(409,"New method document version must be approved")
 old_version=await db.scalar(select(DocumentVersion).where(DocumentVersion.document_id==doc.id,DocumentVersion.version==payload.from_version).with_for_update())
 if old_version is None or old_version.status!="approved":raise HTTPException(409,"The previous method document version must exist and be approved")
 old_validation=await db.scalar(select(MethodValidation.id).where(MethodValidation.method_document_id==doc.id,MethodValidation.method_version==payload.from_version,MethodValidation.status=="approved"))
 if old_validation is None:raise HTTPException(409,"A prior approved validation/verification record for the old method version is required")
 if await db.scalar(select(MethodChangeImpactAssessment.id).where(MethodChangeImpactAssessment.change_code==payload.change_code)):raise HTTPException(409,"Change code already exists")
 existing=await db.scalar(select(MethodChangeImpactAssessment.id).where(MethodChangeImpactAssessment.method_document_id==doc.id,MethodChangeImpactAssessment.from_version==payload.from_version,MethodChangeImpactAssessment.to_version==payload.to_version))
 if existing is not None:raise HTTPException(409,"An impact assessment already exists for this method version transition")
 templates=list((await db.scalars(_locked_method_change_templates_query(doc.id,payload.from_version))).all())
 template_ids=sorted(t.id for t in templates)
 tasks=[]
 if template_ids:
  tasks=list((await db.scalars(_locked_method_change_tasks_query(template_ids))).all())
 task_ids=sorted(t.id for t in tasks)
 reports=[]
 if task_ids:reports=list((await db.scalars(_locked_method_change_reports_query(task_ids))).all())
 item=MethodChangeImpactAssessment(change_code=payload.change_code,method_document_id=doc.id,from_version=payload.from_version,to_version=payload.to_version,change_summary=payload.change_summary,technical_change_details=payload.technical_change_details,impact_evaluation=payload.impact_evaluation,evidence_references=payload.evidence_references,affected_template_ids=template_ids,affected_task_ids=task_ids,affected_report_ids=sorted(r.id for r in reports),status="pending",created_by=actor.id)
 db.add(item)
 try:
  await db.flush()
 except IntegrityError as exc:
  await db.rollback()
  raise HTTPException(409,"Change code or method version transition already exists") from exc
 db.add(MethodChangeImpactEvent(assessment_id=item.id,event_type="impact_assessment_created",details={"document_code":doc.document_code,"from_version":payload.from_version,"to_version":payload.to_version,"affected_template_ids":template_ids,"affected_task_ids":task_ids,"affected_report_ids":sorted(r.id for r in reports)},actor_id=actor.id))
 await write_audit(db,actor_user_id=actor.id,action="laboratory.method_change_impact.create",entity_type="method_change_impact",entity_id=str(item.id),details={**_method_change_impact_audit_snapshot(item),"affected_task_count":len(task_ids),"affected_report_count":len(reports)})
 await db.commit();await db.refresh(item);return item
@router.get("",response_model=list[MethodChangeImpactView])
async def list_change_impacts(_:Annotated[User,Depends(require_permission("laboratory.methods.read"))],db:Annotated[AsyncSession,Depends(get_db)],status_filter:str|None=None):
 q=select(MethodChangeImpactAssessment).order_by(MethodChangeImpactAssessment.created_at.desc(), MethodChangeImpactAssessment.id.desc())
 if status_filter:
  if status_filter not in {"pending","approved","rejected"}:raise HTTPException(422,"Invalid status filter")
  q=q.where(MethodChangeImpactAssessment.status==status_filter)
 return await _load_complete_register_rows(db, q)
@router.get("/paged")
async def list_change_impacts_paged(
    _:Annotated[User,Depends(require_permission("laboratory.methods.read"))],
    db:Annotated[AsyncSession,Depends(get_db)],
    status_filter:str|None=None,
    limit:int=Query(100,ge=1,le=500),
    offset:int=Query(0,ge=0),
):
    filters=[]
    if status_filter:
        if status_filter not in {"pending","approved","rejected"}:
            raise HTTPException(422,"Invalid status filter")
        filters.append(MethodChangeImpactAssessment.status==status_filter)
    total=await db.scalar(select(func.count(MethodChangeImpactAssessment.id)).where(*filters))
    items=list((await db.scalars(select(MethodChangeImpactAssessment).where(*filters).order_by(
        MethodChangeImpactAssessment.created_at.desc(),MethodChangeImpactAssessment.id.desc()
    ).offset(offset).limit(limit))).all())
    return {"items":items,"total":total or 0,"limit":limit,"offset":offset,
            "has_more":offset+len(items)<(total or 0)}
@router.post("/{assessment_id}/review",response_model=MethodChangeImpactView)
async def review_change_impact(assessment_id:int,payload:MethodChangeImpactReview,actor:Annotated[User,Depends(require_permission("laboratory.methods.review"))],db:Annotated[AsyncSession,Depends(get_db)]):
 candidate=await db.get(MethodChangeImpactAssessment,assessment_id)
 if candidate is None:raise HTTPException(404,"Method change impact assessment not found")
 # Lock the controlled method before the assessment row. Report approval and
 # delivery use this same method -> assessment -> report-series lock order.
 doc=await db.get(ControlledDocument,candidate.method_document_id,with_for_update=True)
 if doc is None:raise HTTPException(409,"The controlled method for this impact assessment is missing")
 item=await db.scalar(select(MethodChangeImpactAssessment).where(
  MethodChangeImpactAssessment.id==assessment_id
 ).with_for_update())
 if item is None:raise HTTPException(404,"Method change impact assessment not found")
 if item.method_document_id!=doc.id:raise HTTPException(409,"The method linked to this assessment changed; reload and reassess")
 if item.status!="pending":raise HTTPException(409,"Only pending method change assessments can be reviewed")
 if actor.id==item.created_by:raise HTTPException(403,"Assessment author cannot independently approve the change impact")
 if doc.status!="active" or doc.current_version!=item.to_version:raise HTTPException(409,"The proposed new method version is no longer the current active version; reassess the change")
 new_version=await db.scalar(select(DocumentVersion).where(DocumentVersion.document_id==doc.id,DocumentVersion.version==item.to_version).with_for_update())
 if new_version is None or new_version.status!="approved":raise HTTPException(409,"New method version is no longer approved")
 templates=list((await db.scalars(_locked_method_change_templates_query(doc.id,item.from_version))).all())
 template_ids=sorted(t.id for t in templates)
 tasks=[]
 if template_ids:
  tasks=list((await db.scalars(_locked_method_change_tasks_query(template_ids))).all())
 task_ids=sorted(t.id for t in tasks)
 reports=[]
 if task_ids:
  reports=list((await db.scalars(_locked_method_change_reports_query(task_ids))).all())
 report_ids=sorted(r.id for r in reports)
 _validate_method_change_impact_snapshot(
  recorded_template_ids=item.affected_template_ids,
  current_template_ids=template_ids,
  recorded_task_ids=item.affected_task_ids,
  current_task_ids=task_ids,
  recorded_report_ids=item.affected_report_ids,
  current_report_ids=report_ids,
 )
 if payload.disposition=="revalidation_required":
  validation=await db.scalar(select(MethodValidation.id).where(MethodValidation.method_document_id==doc.id,MethodValidation.method_version==item.to_version,MethodValidation.status=="approved"))
  if validation is None:raise HTTPException(409,"An independently approved method validation/verification for the new version is required before this disposition can be approved")
 item.proposed_disposition=payload.disposition;item.review_conclusion=payload.review_conclusion.strip();item.status="approved";item.reviewed_by=actor.id;item.reviewed_at=datetime.now(timezone.utc)
 db.add(MethodChangeImpactEvent(assessment_id=item.id,event_type="impact_assessment_reviewed",details={"disposition":item.proposed_disposition,"review_conclusion":item.review_conclusion,"affected_template_ids":item.affected_template_ids,"affected_task_ids":item.affected_task_ids,"affected_report_ids":item.affected_report_ids},actor_id=actor.id))
 await write_audit(db,actor_user_id=actor.id,action="laboratory.method_change_impact.review",entity_type="method_change_impact",entity_id=str(item.id),details={**_method_change_impact_audit_snapshot(item),"disposition":item.proposed_disposition,"review_conclusion":item.review_conclusion,"status":item.status,"reviewed_by":item.reviewed_by,"reviewed_at":item.reviewed_at.isoformat() if item.reviewed_at else None})
 await db.commit();await db.refresh(item);return item
def _validate_method_change_application(*, assessment_status: str, disposition: str | None) -> None:
 if assessment_status!="approved" or disposition not in {"no_impact","revalidation_required","retest_required","withdraw_method"}:
  raise HTTPException(409,"Only an independently approved method change impact assessment can be applied")


@router.post("/{assessment_id}/apply",response_model=MethodChangeImpactView)
async def apply_change_impact(assessment_id:int,actor:Annotated[User,Depends(require_permission("laboratory.methods.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
 candidate=await db.get(MethodChangeImpactAssessment,assessment_id)
 if candidate is None:raise HTTPException(404,"Method change impact assessment not found")
 doc=await db.get(ControlledDocument,candidate.method_document_id,with_for_update=True)
 if doc is None or doc.status!="active" or doc.current_version!=candidate.to_version:raise HTTPException(409,"The approved new method version is no longer the current active document version")
 item=await db.scalar(select(MethodChangeImpactAssessment).where(MethodChangeImpactAssessment.id==assessment_id).with_for_update())
 if item is None:raise HTTPException(404,"Method change impact assessment not found")
 if item.method_document_id!=doc.id:raise HTTPException(409,"The method linked to this assessment changed; reload and reassess")
 _validate_method_change_application(assessment_status=item.status,disposition=item.proposed_disposition)
 applied_event=await db.scalar(select(MethodChangeImpactEvent.id).where(
  MethodChangeImpactEvent.assessment_id==item.id,
  MethodChangeImpactEvent.event_type=="impact_assessment_applied",
 ).limit(1).with_for_update())
 if applied_event is not None:raise HTTPException(409,"This approved method change assessment has already been applied")
 if item.proposed_disposition=="revalidation_required":
  validation=await db.scalar(select(MethodValidation.id).where(
   MethodValidation.method_document_id==doc.id,
   MethodValidation.method_version==item.to_version,
   MethodValidation.status=="approved",
  ).with_for_update())
  if validation is None:raise HTTPException(409,"An approved method validation/verification for the new version is required before applying this disposition")
 templates=list((await db.scalars(_locked_method_change_templates_query(doc.id,item.from_version))).all())
 template_ids=sorted(t.id for t in templates)
 tasks=[]
 if template_ids:tasks=list((await db.scalars(_locked_method_change_tasks_query(template_ids))).all())
 task_ids=sorted(t.id for t in tasks)
 reports=[]
 if task_ids:reports=list((await db.scalars(_locked_method_change_reports_query(task_ids))).all())
 report_ids=sorted(r.id for r in reports)
 _validate_method_change_impact_snapshot(
  recorded_template_ids=item.affected_template_ids,current_template_ids=template_ids,
  recorded_task_ids=item.affected_task_ids,current_task_ids=task_ids,
  recorded_report_ids=item.affected_report_ids,current_report_ids=report_ids,
 )
 if any(t.method_version!=item.from_version for t in templates):
  raise HTTPException(409,"An affected template no longer uses the assessed previous method version")
 updated_planned_task_ids=[]
 cancelled_planned_task_ids=[]
 retained_in_progress_task_ids=[]
 for template in templates:
  if item.proposed_disposition=="withdraw_method":
   template.is_active=False
  else:
   template.method_version=item.to_version
 for task in tasks:
  if task.status=="planned":
   if item.proposed_disposition=="withdraw_method":
    task.status="cancelled"
    task.cancelled_at=datetime.now(timezone.utc)
    task.cancellation_reason=f"Controlled method withdrawn by approved change assessment {item.change_code}; create a replacement task if required."
    cancelled_planned_task_ids.append(task.id)
   else:
    if task.method_version not in {None,item.from_version}:
     raise HTTPException(409,"An affected planned task no longer uses the assessed previous method version")
    task.method_version=item.to_version
    updated_planned_task_ids.append(task.id)
  elif task.status=="in_progress":
   retained_in_progress_task_ids.append(task.id)
 now=datetime.now(timezone.utc)
 event_details={
  "change_code":item.change_code,"method_document_id":doc.id,
  "from_version":item.from_version,"to_version":item.to_version,
  "disposition":item.proposed_disposition,
  "updated_template_ids":template_ids if item.proposed_disposition!="withdraw_method" else [],
  "withdrawn_template_ids":template_ids if item.proposed_disposition=="withdraw_method" else [],
  "updated_planned_task_ids":updated_planned_task_ids,
  "cancelled_planned_task_ids":cancelled_planned_task_ids,
  "retained_in_progress_task_ids":retained_in_progress_task_ids,
  "historical_report_ids":report_ids,
  "applied_by":actor.id,"applied_at":now.isoformat(),
 }
 db.add(MethodChangeImpactEvent(assessment_id=item.id,event_type="impact_assessment_applied",details=event_details,actor_id=actor.id))
 await write_audit(db,actor_user_id=actor.id,action="laboratory.method_change_impact.apply",entity_type="method_change_impact",entity_id=str(item.id),details={**_method_change_impact_audit_snapshot(item),**event_details})
 await db.commit();await db.refresh(item);return item


@router.get("/{assessment_id}/events/paged")
async def list_change_impact_events_paged(
    assessment_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.methods.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    if await db.get(MethodChangeImpactAssessment, assessment_id) is None:
        raise HTTPException(404, "Method change impact assessment not found")
    filtered = select(MethodChangeImpactEvent).where(
        MethodChangeImpactEvent.assessment_id == assessment_id
    )
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    rows = list((await db.scalars(
        filtered.order_by(MethodChangeImpactEvent.created_at, MethodChangeImpactEvent.id)
        .offset(offset).limit(limit)
    )).all())
    return {
        "items": [{
            "id": event.id,
            "event_type": event.event_type,
            "details": event.details,
            "actor_id": event.actor_id,
            "created_at": event.created_at,
        } for event in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(rows) < total,
    }


@router.get("/{assessment_id}/events")
async def list_change_impact_events(assessment_id:int,_:Annotated[User,Depends(require_permission("laboratory.methods.read"))],db:Annotated[AsyncSession,Depends(get_db)]):
 if await db.get(MethodChangeImpactAssessment,assessment_id) is None:raise HTTPException(404,"Method change impact assessment not found")
 events=await db.scalars(select(MethodChangeImpactEvent).where(MethodChangeImpactEvent.assessment_id==assessment_id).order_by(MethodChangeImpactEvent.created_at,MethodChangeImpactEvent.id))
 return [{"id":e.id,"event_type":e.event_type,"details":e.details,"actor_id":e.actor_id,"created_at":e.created_at} for e in events]
