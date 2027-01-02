"""Independent trial feedback intake and defect lifecycle API."""
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.trial_feedback import TrialFeedback, TrialFeedbackEvent

router=APIRouter(prefix="/api/laboratory/trial-feedback",tags=["independent trial feedback"])
class FeedbackCreate(BaseModel):
    feedback_code:str=Field(min_length=2,max_length=80)
    source:str=Field(pattern="^(internal_trial|user_acceptance|pilot)$")
    trial_reference:str|None=Field(default=None,max_length=120)
    module:str=Field(min_length=2,max_length=80)
    category:str=Field(pattern="^(bug|usability|workflow|data|security|performance|other)$")
    title:str=Field(min_length=3,max_length=240)
    description:str=Field(min_length=5,max_length=8000)
    reproduction_steps:str|None=Field(default=None,max_length=8000)
    expected_result:str|None=Field(default=None,max_length=4000)
    actual_result:str|None=Field(default=None,max_length=4000)
    severity:str=Field(pattern="^(low|medium|high|critical)$")
    @field_validator("feedback_code","module","title","description",mode="before")
    @classmethod
    def trim(cls,v):
        if isinstance(v,str):
            v=v.strip()
            if not v: raise ValueError("Cannot be blank")
        return v

class Triage(BaseModel):
    decision:str=Field(pattern="^(defect|not_a_defect)$")
    assigned_to:int|None=Field(default=None,gt=0)
    notes:str=Field(min_length=5,max_length=4000)
    defect_reference:str|None=Field(default=None,max_length=160)
class Resolution(BaseModel):
    fix_commit_sha:str=Field(min_length=7,max_length=64)
    fix_version:str=Field(min_length=1,max_length=40)
    resolution_notes:str=Field(min_length=5,max_length=4000)
class Verification(BaseModel):
    result:str=Field(pattern="^(passed|failed)$")
    evidence:str=Field(min_length=5,max_length=4000)
class FeedbackView(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id:int; feedback_code:str; source:str; trial_reference:str|None; module:str; category:str
    title:str; description:str; reproduction_steps:str|None; expected_result:str|None; actual_result:str|None
    severity:str; status:str; created_by:int; assigned_to:int|None; defect_reference:str|None
    fix_commit_sha:str|None; fix_version:str|None; resolution_notes:str|None
    verified_by:int|None; verification_result:str|None; verification_evidence:str|None

async def _event(db,item,actor,action,to_status,notes):
    from_status=item.status
    db.add(TrialFeedbackEvent(feedback_id=item.id,action=action,from_status=from_status,to_status=to_status,notes=notes,actor_user_id=actor.id))
    item.status=to_status
    await db.flush()
    await write_audit(db,actor_user_id=actor.id,action="laboratory.trial_feedback."+action,entity_type="laboratory_trial_feedback",entity_id=str(item.id),details={"from":from_status,"to":to_status})
async def _get(db,id):
    item=await db.get(TrialFeedback,id)
    if item is None: raise HTTPException(404,"Trial feedback not found")
    return item

def _require_verification_ready(item:TrialFeedback)->None:
    if item.status!="ready_for_verification":
        raise HTTPException(409,"Feedback is not awaiting verification; reopened defects must be reassigned to remediation before verification")

@router.post("",response_model=FeedbackView,status_code=201)
async def create_feedback(payload:FeedbackCreate,actor:Annotated[User,Depends(require_permission("laboratory.trial_feedback.submit"))],db:Annotated[AsyncSession,Depends(get_db)]):
    if await db.scalar(select(TrialFeedback.id).where(TrialFeedback.feedback_code==payload.feedback_code)): raise HTTPException(409,"Feedback code already exists")
    item=TrialFeedback(**payload.model_dump(),created_by=actor.id,status="submitted")
    db.add(item); await db.flush()
    await write_audit(db,actor_user_id=actor.id,action="laboratory.trial_feedback.submit",entity_type="laboratory_trial_feedback",entity_id=str(item.id),details={"source":item.source,"category":item.category})
    await db.commit(); await db.refresh(item); return item

@router.get("",response_model=list[FeedbackView])
async def list_feedback(actor:Annotated[User,Depends(require_permission("laboratory.trial_feedback.read"))],db:Annotated[AsyncSession,Depends(get_db)],status:str|None=Query(default=None)):
    q=select(TrialFeedback).order_by(TrialFeedback.id)
    if status: q=q.where(TrialFeedback.status==status)
    return list((await db.scalars(q.limit(500))).all())

@router.post("/{feedback_id}/triage",response_model=FeedbackView)
async def triage(feedback_id:int,payload:Triage,actor:Annotated[User,Depends(require_permission("laboratory.trial_feedback.triage"))],db:Annotated[AsyncSession,Depends(get_db)]):
    item=await _get(db,feedback_id)
    if item.status!="submitted": raise HTTPException(409,"Only submitted feedback can be triaged")
    if actor.id==item.created_by: raise HTTPException(403,"Submitter cannot triage own feedback")
    if payload.decision=="defect" and not payload.assigned_to: raise HTTPException(422,"Defect triage requires an assignee")
    await _event(db,item,actor,"triage","triaged",payload.notes)
    if payload.decision=="defect":
        item.assigned_to=payload.assigned_to; item.defect_reference=payload.defect_reference
        await _event(db,item,actor,"defect_opened","defect_open",payload.notes)
    else: await _event(db,item,actor,"not_a_defect","not_a_defect",payload.notes)
    await db.commit(); await db.refresh(item); return item

@router.post("/{feedback_id}/start",response_model=FeedbackView)
async def start_work(feedback_id:int,actor:Annotated[User,Depends(require_permission("laboratory.trial_feedback.resolve"))],db:Annotated[AsyncSession,Depends(get_db)]):
    item=await _get(db,feedback_id)
    if item.status not in {"defect_open","reopened"} or item.assigned_to!=actor.id: raise HTTPException(403,"Only assigned defect owner can start or resume work")
    action="work_started" if item.status=="defect_open" else "rework_started"
    await _event(db,item,actor,action,"in_progress","Assigned defect owner started or resumed remediation")
    await db.commit(); await db.refresh(item); return item

@router.post("/{feedback_id}/resolve",response_model=FeedbackView)
async def resolve(feedback_id:int,payload:Resolution,actor:Annotated[User,Depends(require_permission("laboratory.trial_feedback.resolve"))],db:Annotated[AsyncSession,Depends(get_db)]):
    item=await _get(db,feedback_id)
    if item.status!="in_progress" or item.assigned_to!=actor.id: raise HTTPException(403,"Only assigned defect owner can submit resolution")
    item.fix_commit_sha=payload.fix_commit_sha; item.fix_version=payload.fix_version; item.resolution_notes=payload.resolution_notes
    await _event(db,item,actor,"ready_for_verification","ready_for_verification",payload.resolution_notes)
    await db.commit(); await db.refresh(item); return item

@router.post("/{feedback_id}/verify",response_model=FeedbackView)
async def verify(feedback_id:int,payload:Verification,actor:Annotated[User,Depends(require_permission("laboratory.trial_feedback.verify"))],db:Annotated[AsyncSession,Depends(get_db)]):
    item=await _get(db,feedback_id)
    _require_verification_ready(item)
    if actor.id in {item.created_by,item.assigned_to}: raise HTTPException(403,"Verification must be independent of submitter and implementer")
    item.verified_by=actor.id; item.verified_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc); item.verification_result=payload.result; item.verification_evidence=payload.evidence
    if payload.result=="passed":
        await _event(db,item,actor,"verified","verified",payload.evidence)
        item.verified_by=actor.id
    else:
        await _event(db,item,actor,"reopened","reopened",payload.evidence)
    await db.commit(); await db.refresh(item); return item

@router.post("/{feedback_id}/close",response_model=FeedbackView)
async def close_feedback(feedback_id:int,actor:Annotated[User,Depends(require_permission("laboratory.trial_feedback.verify"))],db:Annotated[AsyncSession,Depends(get_db)]):
    item=await _get(db,feedback_id)
    if item.status!="verified": raise HTTPException(409,"Only independently verified feedback can be closed")
    if actor.id in {item.created_by,item.assigned_to,item.verified_by}: raise HTTPException(403,"Closure must be performed by an independent quality authority")
    await _event(db,item,actor,"closed","closed","Closed after independent successful verification")
    await db.commit(); await db.refresh(item); return item
