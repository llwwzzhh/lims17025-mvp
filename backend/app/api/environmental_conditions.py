"""Manual environmental condition monitoring with automatic NC on excursions."""
from datetime import datetime,timezone
from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy import func,select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.environmental_conditions import EnvironmentalConditionLimit,EnvironmentalConditionReading
from app.models.core import Equipment,EquipmentUsageRecord,Sample,TestTask
from app.models.quality import Nonconformity,NonconformityEvent
from app.schemas_environmental_conditions import EnvironmentalLimitCreate,EnvironmentalLimitReview,EnvironmentalLimitView,EnvironmentalReadingCreate,EnvironmentalReadingView,EnvironmentalImpactAssessmentReview
router=APIRouter(prefix="/api/environmental-conditions",tags=["laboratory environment monitoring"])

async def _load_complete_environmental_rows(db: AsyncSession, query, batch_size: int = 500):
    """Load complete environmental registers and review history in bounded batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)




def _locked_environmental_limit_scope_query(location: str, parameter: str):
 return select(EnvironmentalConditionLimit).where(
  EnvironmentalConditionLimit.location==location,
  EnvironmentalConditionLimit.parameter==parameter,
 ).order_by(EnvironmentalConditionLimit.id).with_for_update()


def _overlapping_approved_environmental_limits_query(item: EnvironmentalConditionLimit):
 conditions=[
  EnvironmentalConditionLimit.location==item.location,
  EnvironmentalConditionLimit.parameter==item.parameter,
  EnvironmentalConditionLimit.status=="approved",
  EnvironmentalConditionLimit.id!=item.id,
  (EnvironmentalConditionLimit.effective_until.is_(None) | (EnvironmentalConditionLimit.effective_until>item.effective_from)),
 ]
 if item.effective_until is not None:
  conditions.append(EnvironmentalConditionLimit.effective_from<item.effective_until)
 return select(EnvironmentalConditionLimit).where(*conditions).order_by(
  EnvironmentalConditionLimit.id
 )


def as_utc(value:datetime)->datetime:
 return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _is_within_effective_period(measured_at: datetime, effective_from: datetime, effective_until: datetime | None) -> bool:
 """Use a half-open [effective_from, effective_until) interval consistently."""
 measured = as_utc(measured_at)
 start = as_utc(effective_from)
 end = as_utc(effective_until) if effective_until is not None else None
 return measured >= start and (end is None or measured < end)

def _environmental_impact_candidates_query(*, location: str, measured_at: datetime):
 from sqlalchemy import or_
 moment = as_utc(measured_at)
 return (select(TestTask, Sample, Equipment, EquipmentUsageRecord)
  .join(Sample, Sample.id == TestTask.sample_id)
  .join(EquipmentUsageRecord, EquipmentUsageRecord.task_id == TestTask.id)
  .join(Equipment, Equipment.id == EquipmentUsageRecord.equipment_id)
  .where(Equipment.location == location, EquipmentUsageRecord.started_at <= moment,
         or_(EquipmentUsageRecord.ended_at.is_(None), EquipmentUsageRecord.ended_at >= moment))
  .order_by(TestTask.id, EquipmentUsageRecord.id))



def _environmental_impact_review_history_base_query(nonconformity_id: int):
 return select(NonconformityEvent).where(
  NonconformityEvent.nonconformity_id == nonconformity_id,
  NonconformityEvent.event_type == "environmental_impact_assessment_reviewed",
 ).order_by(NonconformityEvent.created_at, NonconformityEvent.id)


def _environmental_impact_review_history_query(nonconformity_id: int):
 """Keep the legacy response bounded; the paged endpoint exposes full history."""
 return _environmental_impact_review_history_base_query(nonconformity_id).limit(500)

def _validate_environmental_impact_review(*, outcome: str, reviewed_task_ids: list[int], reviewed_usage_record_ids: list[int], candidate_task_ids: set[int], candidate_usage_record_ids: set[int], nonconformity_created_by: int, reviewer_id: int) -> None:
 if reviewer_id == nonconformity_created_by:
  raise HTTPException(403, "The nonconformity creator cannot independently review its environmental impact")
 if len(set(reviewed_task_ids)) != len(reviewed_task_ids):
  raise HTTPException(422, "Reviewed task IDs must be unique")
 if len(set(reviewed_usage_record_ids)) != len(reviewed_usage_record_ids):
  raise HTTPException(422, "Reviewed equipment usage record IDs must be unique")
 unknown_tasks = set(reviewed_task_ids) - candidate_task_ids
 unknown_usage = set(reviewed_usage_record_ids) - candidate_usage_record_ids
 if unknown_tasks or unknown_usage:
  raise HTTPException(422, "Reviewed task and equipment usage IDs must belong to the current impact candidate set")
 if outcome == "impact_confirmed" and not (reviewed_task_ids or reviewed_usage_record_ids):
  raise HTTPException(422, "Confirmed impact requires at least one affected task or equipment usage record")
 if outcome == "no_impact" and (reviewed_task_ids or reviewed_usage_record_ids):
  raise HTTPException(422, "No-impact conclusion cannot list affected tasks or equipment usage records")

def _environmental_excursion_quality_snapshot(*, nonconformity, event, reading=None) -> dict | None:
 if nonconformity is None:
  return None
 return {
  "nonconformity_id": nonconformity.id,
  "nc_code": nonconformity.nc_code,
  "title": nonconformity.title,
  "description": nonconformity.description,
  "source": nonconformity.source,
  "risk_level": nonconformity.risk_level,
  "risk_assessment": nonconformity.risk_assessment,
  "immediate_action": nonconformity.immediate_action,
  "owner_id": nonconformity.owner_id,
  "status": nonconformity.status,
  "reading": {"reading_id": reading.id, "measured_at": as_utc(reading.measured_at).isoformat(), "measured_value": reading.measured_value, "instrument_reference": reading.instrument_reference, "within_limits": reading.within_limits} if reading is not None else None,
  "detection_event": {
   "event_id": event.id,
   "event_type": event.event_type,
   "details": dict(event.details or {}),
   "actor_id": event.actor_id,
  } if event is not None else None,
 }


def _environmental_reading_audit_details(*, limit, measured_value: float, measured_at: datetime,
                                          instrument_reference: str, notes: str | None,
                                          within_limits: bool, nonconformity_id: int | None,
                                          quality_snapshot: dict | None = None) -> dict:
 """Capture the actual observation and approved criteria in the audit record."""
 return {
  "limit_id": limit.id,
  "limit_code": limit.limit_code,
  "location": limit.location,
  "parameter": limit.parameter,
  "approved_limit_snapshot": {
   "unit": limit.unit,
   "minimum_value": limit.minimum_value,
   "maximum_value": limit.maximum_value,
   "effective_from": as_utc(limit.effective_from).isoformat(),
   "effective_until": as_utc(limit.effective_until).isoformat() if limit.effective_until else None,
   "method_reference": limit.method_reference,
   "status": limit.status,
   "created_by": limit.created_by,
   "created_at": as_utc(limit.created_at).isoformat() if limit.created_at else None,
   "reviewed_by": limit.reviewed_by,
   "reviewed_at": as_utc(limit.reviewed_at).isoformat() if limit.reviewed_at else None,
   "review_conclusion": limit.review_conclusion,
  },
  "measured_value": measured_value,
  "measured_at": as_utc(measured_at).isoformat(),
  "unit": limit.unit,
  "minimum_value": limit.minimum_value,
  "maximum_value": limit.maximum_value,
  "instrument_reference": instrument_reference,
  "notes": notes,
  "within_limits": within_limits,
  "nonconformity_id": nonconformity_id,
  "environmental_excursion_quality_snapshot": quality_snapshot,
 }

@router.post("/limits",response_model=EnvironmentalLimitView,status_code=201)
async def create_limit(payload:EnvironmentalLimitCreate,actor:Annotated[User,Depends(require_permission("laboratory.environment.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
 if await db.scalar(select(EnvironmentalConditionLimit.id).where(EnvironmentalConditionLimit.limit_code==payload.limit_code)):raise HTTPException(409,"Limit code already exists")
 item=EnvironmentalConditionLimit(**payload.model_dump(),created_by=actor.id,status="draft")
 db.add(item)
 try:
  await db.flush()
 except IntegrityError as exc:
  await db.rollback()
  raise HTTPException(409,"Limit code already exists") from exc
 await write_audit(db,actor_user_id=actor.id,action="laboratory.environment.limit.create",entity_type="environmental_limit",entity_id=str(item.id),details={"code":item.limit_code,"location":item.location,"parameter":item.parameter})
 await db.commit();await db.refresh(item);return item
@router.get("/limits",response_model=list[EnvironmentalLimitView])
async def list_limits(_:Annotated[User,Depends(require_permission("laboratory.environment.read"))],db:Annotated[AsyncSession,Depends(get_db)]):
 return await _load_complete_environmental_rows(db, select(EnvironmentalConditionLimit).order_by(EnvironmentalConditionLimit.location, EnvironmentalConditionLimit.parameter, EnvironmentalConditionLimit.id))
@router.post("/limits/{limit_id}/review",response_model=EnvironmentalLimitView)
async def review_limit(limit_id:int,payload:EnvironmentalLimitReview,actor:Annotated[User,Depends(require_permission("laboratory.environment.review"))],db:Annotated[AsyncSession,Depends(get_db)]):
 candidate=await db.get(EnvironmentalConditionLimit,limit_id)
 if candidate is None:raise HTTPException(404,"Environmental limit not found")
 scope_rows=list((await db.scalars(_locked_environmental_limit_scope_query(candidate.location,candidate.parameter))).all())
 item=next((row for row in scope_rows if row.id==limit_id),None)
 if item is None:raise HTTPException(404,"Environmental limit not found")
 if item.status!="draft":raise HTTPException(409,"Only draft limits can be reviewed")
 if actor.id==item.created_by:raise HTTPException(403,"Limit author cannot independently approve the limit")
 if payload.status=="approved":
  overlaps=list((await db.scalars(_overlapping_approved_environmental_limits_query(item))).all())
  if overlaps:raise HTTPException(409,"An approved environmental limit already overlaps this location and parameter period")
 item.status=payload.status;item.reviewed_by=actor.id;item.reviewed_at=datetime.now(timezone.utc);item.review_conclusion=payload.conclusion
 await write_audit(db,actor_user_id=actor.id,action="laboratory.environment.limit.review",entity_type="environmental_limit",entity_id=str(item.id),details={"status":item.status,"conclusion":payload.conclusion})
 await db.commit();await db.refresh(item);return item
@router.post("/readings",response_model=EnvironmentalReadingView,status_code=201)
async def record_reading(payload:EnvironmentalReadingCreate,actor:Annotated[User,Depends(require_permission("laboratory.environment.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
 limit=await db.get(EnvironmentalConditionLimit,payload.limit_id,with_for_update=True)
 if limit is None or limit.status!="approved":raise HTTPException(409,"Reading requires an approved environmental limit")
 if not _is_within_effective_period(payload.measured_at, limit.effective_from, limit.effective_until):raise HTTPException(422,"Measurement timestamp is outside the approved limit effective period")
 within=(limit.minimum_value is None or payload.measured_value>=limit.minimum_value) and (limit.maximum_value is None or payload.measured_value<=limit.maximum_value)
 measured_at=as_utc(payload.measured_at)
 nc=None
 nc_event=None
 if not within:
  code=f"ENV-{limit.limit_code}-{measured_at.strftime('%Y%m%d%H%M%S')}"[:80]
  nc=Nonconformity(nc_code=code,title=f"环境条件超限：{limit.location} {limit.parameter}",description=f"监测值 {payload.measured_value} {limit.unit} 超出批准范围 [{limit.minimum_value},{limit.maximum_value}]。仪器/记录引用：{payload.instrument_reference}。说明：{payload.notes or '无'}",source="environmental_condition",risk_level="medium",risk_assessment="环境条件偏离受控范围，需评估其对同期光电耦合器样品、检测设备、原始数据和结果有效性的影响。",immediate_action="暂停受影响区域内可能受环境条件影响的检测活动，标识并隔离相关样品和记录，完成影响评估后再恢复。",owner_id=actor.id,created_by=actor.id,status="open")
  db.add(nc);await db.flush()
  nc_event=NonconformityEvent(nonconformity_id=nc.id,event_type="environmental_excursion_detected",details={"limit_id":limit.id,"limit_code":limit.limit_code,"location":limit.location,"parameter":limit.parameter,"measured_value":payload.measured_value,"unit":limit.unit,"minimum_value":limit.minimum_value,"maximum_value":limit.maximum_value,"measured_at":measured_at.isoformat(),"instrument_reference":payload.instrument_reference},actor_id=actor.id)
  db.add(nc_event)
  await db.flush()
 reading=EnvironmentalConditionReading(limit_id=limit.id,measured_value=payload.measured_value,measured_at=payload.measured_at,instrument_reference=payload.instrument_reference,notes=payload.notes,within_limits=within,nonconformity_id=nc.id if nc else None,recorded_by=actor.id)
 db.add(reading);await db.flush()
 if nc_event is not None:
  nc_event.details={**dict(nc_event.details or {}),"environmental_reading_id":reading.id}
  await db.flush()
 await write_audit(db,actor_user_id=actor.id,action="laboratory.environment.reading.record",entity_type="environmental_reading",entity_id=str(reading.id),details=_environmental_reading_audit_details(limit=limit, measured_value=payload.measured_value, measured_at=measured_at, instrument_reference=payload.instrument_reference, notes=payload.notes, within_limits=within, nonconformity_id=nc.id if nc else None,
  quality_snapshot=_environmental_excursion_quality_snapshot(nonconformity=nc, event=nc_event, reading=reading)))
 await db.commit();await db.refresh(reading);return reading


@router.get("/readings/{reading_id}/impact-candidates")
async def environmental_reading_impact_candidates(reading_id: int, _: Annotated[User, Depends(require_permission("laboratory.environment.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
 reading = await db.get(EnvironmentalConditionReading, reading_id)
 if reading is None: raise HTTPException(404, "Environmental reading not found")
 limit = await db.get(EnvironmentalConditionLimit, reading.limit_id)
 if limit is None: raise HTTPException(409, "Environmental limit for reading is unavailable")
 rows = (await db.execute(_environmental_impact_candidates_query(location=limit.location, measured_at=reading.measured_at))).all()
 return {"reading_id": reading.id, "location": limit.location, "measured_at": as_utc(reading.measured_at).isoformat(), "impact_assessment_status": "review_required", "candidates": [{"task_id": task.id, "task_code": task.task_code, "task_status": task.status, "sample_id": sample.id, "sample_code": sample.sample_code, "equipment_id": equipment.id, "equipment_code": equipment.equipment_code, "usage_record_id": usage.id, "usage_started_at": as_utc(usage.started_at).isoformat(), "usage_ended_at": as_utc(usage.ended_at).isoformat() if usage.ended_at else None, "candidate_reason": "equipment_usage_overlaps_excursion_reading_timestamp", "result_validity": "not_assessed"} for task, sample, equipment, usage in rows]}

@router.post("/readings/{reading_id}/impact-assessment")
async def review_environmental_reading_impact(reading_id: int, payload: EnvironmentalImpactAssessmentReview, actor: Annotated[User, Depends(require_permission("laboratory.environment.review"))], db: Annotated[AsyncSession, Depends(get_db)]):
 reading = await db.get(EnvironmentalConditionReading, reading_id, with_for_update=True)
 if reading is None:
  raise HTTPException(404, "Environmental reading not found")
 if reading.within_limits or reading.nonconformity_id is None:
  raise HTTPException(409, "Impact review requires an environmental excursion linked to a nonconformity")
 nc = await db.get(Nonconformity, reading.nonconformity_id, with_for_update=True)
 if nc is None:
  raise HTTPException(409, "Environmental excursion nonconformity is unavailable")
 if nc.source != "environmental_condition":
  raise HTTPException(409, "Linked nonconformity is not an environmental excursion")
 if nc.status in {"closed", "cancelled"}:
  raise HTTPException(409, "Closed or cancelled nonconformities cannot receive a new impact review")
 limit = await db.get(EnvironmentalConditionLimit, reading.limit_id)
 if limit is None:
  raise HTTPException(409, "Environmental limit for reading is unavailable")
 rows = (await db.execute(_environmental_impact_candidates_query(location=limit.location, measured_at=reading.measured_at))).all()
 candidate_task_ids = {task.id for task, _sample, _equipment, _usage in rows}
 candidate_usage_record_ids = {usage.id for _task, _sample, _equipment, usage in rows}
 _validate_environmental_impact_review(outcome=payload.outcome, reviewed_task_ids=payload.reviewed_task_ids, reviewed_usage_record_ids=payload.reviewed_usage_record_ids, candidate_task_ids=candidate_task_ids, candidate_usage_record_ids=candidate_usage_record_ids, nonconformity_created_by=nc.created_by, reviewer_id=actor.id)
 now = datetime.now(timezone.utc)
 details = {
  "reading_id": reading.id,
  "nonconformity_id": nc.id,
  "outcome": payload.outcome,
  "rationale": payload.rationale,
  "reviewed_task_ids": sorted(payload.reviewed_task_ids),
  "reviewed_usage_record_ids": sorted(payload.reviewed_usage_record_ids),
  "candidate_task_ids_at_review": sorted(candidate_task_ids),
  "candidate_usage_record_ids_at_review": sorted(candidate_usage_record_ids),
  "evidence_reference": payload.evidence_reference,
  "reviewed_by": actor.id,
  "reviewed_at": now.isoformat(),
  "result_validity": "not_assessed",
  "candidate_scope": "equipment_usage_overlaps_excursion_reading_timestamp",
 }
 event = NonconformityEvent(nonconformity_id=nc.id, event_type="environmental_impact_assessment_reviewed", details=details, actor_id=actor.id)
 db.add(event)
 await write_audit(db, actor_user_id=actor.id, action="laboratory.environment.impact_assessment.review", entity_type="environmental_reading", entity_id=str(reading.id), details=details)
 await db.commit()
 await db.refresh(event)
 return {"reading_id": reading.id, "nonconformity_id": nc.id, "review_event_id": event.id, **details}


@router.get("/readings/{reading_id}/impact-assessments")
async def list_environmental_reading_impact_assessments(reading_id: int, _: Annotated[User, Depends(require_permission("laboratory.environment.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
 reading = await db.get(EnvironmentalConditionReading, reading_id)
 if reading is None:
  raise HTTPException(404, "Environmental reading not found")
 if reading.nonconformity_id is None:
  return {"reading_id": reading.id, "reviews": []}
 events = (await db.scalars(_environmental_impact_review_history_query(reading.nonconformity_id))).all()
 return {
  "reading_id": reading.id,
  "nonconformity_id": reading.nonconformity_id,
  "reviews": [{
   "event_id": event.id,
   "event_type": event.event_type,
   "actor_id": event.actor_id,
   "created_at": as_utc(event.created_at).isoformat(),
   **dict(event.details or {}),
  } for event in events],
 }

@router.get("/readings/{reading_id}/impact-assessments/paged")
async def list_environmental_reading_impact_assessments_paged(
 reading_id: int,
 _: Annotated[User, Depends(require_permission("laboratory.environment.read"))],
 db: Annotated[AsyncSession, Depends(get_db)],
 limit: int = 100,
 offset: int = 0,
):
 if limit < 1 or limit > 500 or offset < 0:
  raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
 reading = await db.get(EnvironmentalConditionReading, reading_id)
 if reading is None:
  raise HTTPException(404, "Environmental reading not found")
 if reading.nonconformity_id is None:
  return {"reading_id": reading.id, "nonconformity_id": None, "reviews": [], "total": 0, "limit": limit, "offset": offset, "has_more": False}
 base = _environmental_impact_review_history_base_query(reading.nonconformity_id)
 total = await db.scalar(select(func.count()).select_from(base.order_by(None).subquery()))
 events = (await db.scalars(base.limit(limit).offset(offset))).all()
 reviews = [{
  "event_id": event.id,
  "event_type": event.event_type,
  "actor_id": event.actor_id,
  "created_at": as_utc(event.created_at).isoformat(),
  **dict(event.details or {}),
 } for event in events]
 return {
  "reading_id": reading.id,
  "nonconformity_id": reading.nonconformity_id,
  "reviews": reviews,
  "total": int(total or 0),
  "limit": limit,
  "offset": offset,
  "has_more": offset + len(reviews) < int(total or 0),
 }


def _environmental_readings_query(limit_id: int | None = None, excursions_only: bool = False):
 q=select(EnvironmentalConditionReading)
 if limit_id is not None:q=q.where(EnvironmentalConditionReading.limit_id==limit_id)
 if excursions_only:q=q.where(EnvironmentalConditionReading.within_limits.is_(False))
 return q


@router.get("/readings",response_model=list[EnvironmentalReadingView])
async def list_readings(_:Annotated[User,Depends(require_permission("laboratory.environment.read"))],db:Annotated[AsyncSession,Depends(get_db)],limit_id:int|None=None,excursions_only:bool=False):
 q=_environmental_readings_query(limit_id,excursions_only).order_by(EnvironmentalConditionReading.measured_at.desc(), EnvironmentalConditionReading.id.desc())
 return await _load_complete_environmental_rows(db, q)


@router.get("/readings/paged")
async def list_readings_paged(
 _:Annotated[User,Depends(require_permission("laboratory.environment.read"))],
 db:Annotated[AsyncSession,Depends(get_db)],
 limit_id:int|None=None,
 excursions_only:bool=False,
 limit:int=Query(default=100,ge=1,le=500),
 offset:int=Query(default=0,ge=0),
):
 filtered=_environmental_readings_query(limit_id,excursions_only)
 total=int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
 query=filtered.order_by(EnvironmentalConditionReading.measured_at.desc(),EnvironmentalConditionReading.id.desc()).offset(offset).limit(limit)
 items=list((await db.scalars(query)).all())
 return {"items":items,"total":total,"limit":limit,"offset":offset,"has_more":offset+len(items)<total}
