"""Required-reading assignment and user acknowledgement workflow."""
from datetime import datetime,timezone
from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy import func,select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import ControlledDocument,DocumentVersion
from app.models.identity import User
from app.models.document_read_assignments import DocumentReadAssignment,DocumentReadAssignmentEvent
from app.schemas_document_read_assignments import DocumentReadAssignmentCreate,DocumentReadAcknowledge,DocumentReadAssignmentView
router=APIRouter(prefix="/api/document-read-assignments",tags=["controlled document reading"])

async def _load_complete_document_read_rows(db: AsyncSession, query, batch_size: int = 500):
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)


def _locked_document_read_assignment_query(assignment_id:int):
 return select(DocumentReadAssignment).where(DocumentReadAssignment.id==assignment_id).with_for_update()

def _locked_document_version_query(version_id:int):
 return select(DocumentVersion).where(DocumentVersion.id==version_id).with_for_update()

def _locked_controlled_document_query(document_id:int):
 return select(ControlledDocument).where(ControlledDocument.id==document_id).with_for_update()

def _validate_document_read_due_at(due_at:datetime|None, *, now:datetime|None=None)->None:
 if due_at is None:return
 current=now or datetime.now(timezone.utc)
 due=due_at.replace(tzinfo=timezone.utc) if due_at.tzinfo is None else due_at.astimezone(timezone.utc)
 current=current.replace(tzinfo=timezone.utc) if current.tzinfo is None else current.astimezone(timezone.utc)
 if due<=current:raise HTTPException(422,"Required-reading due date must be in the future")
@router.post("",response_model=DocumentReadAssignmentView,status_code=201)
async def assign_reading(payload:DocumentReadAssignmentCreate,actor:Annotated[User,Depends(require_permission("documents.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
 _validate_document_read_due_at(payload.due_at)
 candidate=await db.get(DocumentVersion,payload.document_version_id)
 if candidate is None:raise HTTPException(409,"Required reading must reference an approved document version")
 document=await db.scalar(_locked_controlled_document_query(candidate.document_id))
 version=await db.scalar(_locked_document_version_query(payload.document_version_id))
 if version is None or version.status!="approved":raise HTTPException(409,"Required reading must reference an approved document version")
 if document is None or document.status!="active" or document.current_version!=version.version:raise HTTPException(409,"Required reading must reference the current active document version")
 target=await db.get(User,payload.user_id)
 if target is None or not target.is_active:raise HTTPException(422,"Assignee must be an active user")
 if await db.scalar(select(DocumentReadAssignment.id).where(DocumentReadAssignment.document_version_id==version.id,DocumentReadAssignment.user_id==target.id)):raise HTTPException(409,"This user is already assigned this document version")
 item=DocumentReadAssignment(document_version_id=version.id,user_id=target.id,assigned_by=actor.id,due_at=payload.due_at,status="assigned")
 db.add(item);await db.flush()
 db.add(DocumentReadAssignmentEvent(assignment_id=item.id,event_type="assigned",details={"document_code":document.document_code,"version":version.version,"due_at":payload.due_at.isoformat() if payload.due_at else None},actor_id=actor.id))
 await write_audit(db,actor_user_id=actor.id,action="documents.reading.assign",entity_type="document_read_assignment",entity_id=str(item.id),details={"document_version_id":version.id,"user_id":target.id})
 await db.commit();await db.refresh(item);return item
@router.get("/mine",response_model=list[DocumentReadAssignmentView])
async def my_assignments(actor:Annotated[User,Depends(require_permission("documents.read"))],db:Annotated[AsyncSession,Depends(get_db)]):
 return await _load_complete_document_read_rows(db,select(DocumentReadAssignment).where(DocumentReadAssignment.user_id==actor.id).order_by(DocumentReadAssignment.created_at.desc(),DocumentReadAssignment.id.desc()))
@router.get("",response_model=list[DocumentReadAssignmentView])
async def list_assignments(_:Annotated[User,Depends(require_permission("documents.manage"))],db:Annotated[AsyncSession,Depends(get_db)],user_id:int|None=None,status_filter:str|None=None):
 q=select(DocumentReadAssignment).order_by(DocumentReadAssignment.created_at.desc(),DocumentReadAssignment.id.desc())
 if user_id is not None:q=q.where(DocumentReadAssignment.user_id==user_id)
 if status_filter:
  if status_filter not in {"assigned","acknowledged"}:raise HTTPException(422,"Invalid status filter")
  q=q.where(DocumentReadAssignment.status==status_filter)
 return await _load_complete_document_read_rows(db,q)
@router.get("/mine/paged")
async def my_assignments_paged(
 actor:Annotated[User,Depends(require_permission("documents.read"))],
 db:Annotated[AsyncSession,Depends(get_db)],
 limit:int=Query(100,ge=1,le=500),
 offset:int=Query(0,ge=0),
):
 """Return the current user's required-reading assignments as a stable page."""
 filters=(DocumentReadAssignment.user_id==actor.id,)
 total=await db.scalar(select(func.count(DocumentReadAssignment.id)).where(*filters))
 rows=list((await db.scalars(
  select(DocumentReadAssignment).where(*filters).order_by(
   DocumentReadAssignment.created_at.desc(),DocumentReadAssignment.id.desc()
  ).offset(offset).limit(limit)
 )).all())
 return {"items":rows,"total":total or 0,"limit":limit,"offset":offset,
         "has_more":offset+len(rows)<(total or 0)}


@router.get("/paged")
async def list_assignments_paged(
 _:Annotated[User,Depends(require_permission("documents.manage"))],
 db:Annotated[AsyncSession,Depends(get_db)],
 user_id:int|None=None,
 status_filter:str|None=None,
 limit:int=Query(100,ge=1,le=500),
 offset:int=Query(0,ge=0),
):
 """Return a stable page of required-reading assignments with complete counts."""
 filters=[]
 if user_id is not None:filters.append(DocumentReadAssignment.user_id==user_id)
 if status_filter:
  if status_filter not in {"assigned","acknowledged"}:raise HTTPException(422,"Invalid status filter")
  filters.append(DocumentReadAssignment.status==status_filter)
 total=await db.scalar(select(func.count(DocumentReadAssignment.id)).where(*filters))
 query=select(DocumentReadAssignment).where(*filters).order_by(
  DocumentReadAssignment.created_at.desc(),DocumentReadAssignment.id.desc()
 ).offset(offset).limit(limit)
 items=list((await db.scalars(query)).all())
 return {"items":items,"total":total or 0,"limit":limit,"offset":offset,
         "has_more":offset+len(items)<(total or 0)}


@router.post("/{assignment_id}/acknowledge",response_model=DocumentReadAssignmentView)
async def acknowledge(assignment_id:int,payload:DocumentReadAcknowledge,actor:Annotated[User,Depends(require_permission("documents.read"))],db:Annotated[AsyncSession,Depends(get_db)]):
 item=await db.scalar(_locked_document_read_assignment_query(assignment_id))
 if item is None:raise HTTPException(404,"Reading assignment not found")
 if item.user_id!=actor.id:raise HTTPException(403,"Only the assigned user may acknowledge this document")
 if item.status!="assigned":raise HTTPException(409,"Document reading has already been acknowledged")
 item.status="acknowledged";item.acknowledged_at=datetime.now(timezone.utc);item.acknowledgement_text=payload.acknowledgement_text.strip()
 db.add(DocumentReadAssignmentEvent(assignment_id=item.id,event_type="acknowledged",details={"acknowledgement_text":item.acknowledgement_text},actor_id=actor.id))
 await write_audit(db,actor_user_id=actor.id,action="documents.reading.acknowledge",entity_type="document_read_assignment",entity_id=str(item.id),details={"document_version_id":item.document_version_id})
 await db.commit();await db.refresh(item);return item
def _overdue_document_read_assignments_base_query(*, at:datetime):
 return (
  select(DocumentReadAssignment)
  .where(
   DocumentReadAssignment.status=="assigned",
   DocumentReadAssignment.due_at.is_not(None),
   DocumentReadAssignment.due_at<=at,
  )
  .order_by(DocumentReadAssignment.due_at.asc(),DocumentReadAssignment.id.asc())
 )


def _overdue_document_read_assignments_query(*, at:datetime):
 """Keep the legacy endpoint bounded while the paged endpoint exposes all matches."""
 return _overdue_document_read_assignments_base_query(at=at).limit(1000)


@router.get("/overdue/paged")
async def overdue_assignments_paged(
 actor:Annotated[User,Depends(require_permission("documents.manage"))],
 db:Annotated[AsyncSession,Depends(get_db)],
 limit:int=Query(100,ge=1,le=500),
 offset:int=Query(0,ge=0),
):
 """Return all overdue required readings with stable bounded pagination."""
 now=datetime.now(timezone.utc)
 filters=(
  DocumentReadAssignment.status=="assigned",
  DocumentReadAssignment.due_at.is_not(None),
  DocumentReadAssignment.due_at<=now,
 )
 total=await db.scalar(select(func.count(DocumentReadAssignment.id)).where(*filters))
 rows=list((await db.scalars(
  _overdue_document_read_assignments_base_query(at=now).offset(offset).limit(limit)
 )).all())
 return {"items":rows,"total":total or 0,"limit":limit,"offset":offset,
         "has_more":offset+len(rows)<(total or 0)}


@router.get("/overdue",response_model=list[DocumentReadAssignmentView])
async def overdue_assignments(
 actor:Annotated[User,Depends(require_permission("documents.manage"))],
 db:Annotated[AsyncSession,Depends(get_db)],
):
 """List unacknowledged required readings whose due date has passed."""
 now=datetime.now(timezone.utc)
 return list((await db.scalars(_overdue_document_read_assignments_query(at=now))).all())


@router.get("/{assignment_id}/events")
async def assignment_events(assignment_id:int,actor:Annotated[User,Depends(require_permission("documents.read"))],db:Annotated[AsyncSession,Depends(get_db)]):
 item=await db.get(DocumentReadAssignment,assignment_id)
 if item is None:raise HTTPException(404,"Reading assignment not found")
 if item.user_id!=actor.id and not any("documents.manage" in (r.permissions or []) or "*" in (r.permissions or []) for r in actor.roles):raise HTTPException(403,"Not permitted to view another user's reading history")
 events=await db.scalars(select(DocumentReadAssignmentEvent).where(DocumentReadAssignmentEvent.assignment_id==assignment_id).order_by(DocumentReadAssignmentEvent.created_at,DocumentReadAssignmentEvent.id))
 return [{"id":e.id,"event_type":e.event_type,"details":e.details,"actor_id":e.actor_id,"created_at":e.created_at} for e in events]
