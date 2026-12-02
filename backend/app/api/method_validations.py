"""Controlled method verification and validation workflow."""
from datetime import datetime,timezone
from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import ControlledDocument
from app.models.identity import User
from app.models.method_validation import MethodValidation
from app.schemas_method_validation import MethodValidationCreate,MethodValidationReview,MethodValidationView
router=APIRouter(prefix="/api/method-validations",tags=["method verification and validation"])
@router.post("",response_model=MethodValidationView,status_code=201)
async def create_validation(payload:MethodValidationCreate,actor:Annotated[User,Depends(require_permission("laboratory.methods.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
    doc=await db.get(ControlledDocument,payload.method_document_id,with_for_update=True)
    if doc is None or doc.status!="active" or doc.current_version!=payload.method_version: raise HTTPException(409,"Record must reference the exact current active controlled method version")
    if await db.scalar(select(MethodValidation.id).where(MethodValidation.validation_code==payload.validation_code)): raise HTTPException(409,"Validation code already exists")
    item=MethodValidation(**payload.model_dump(),created_by=actor.id,status="draft")
    db.add(item);await db.flush()
    await write_audit(db,actor_user_id=actor.id,action="laboratory.method_validation.create",entity_type="method_validation",entity_id=str(item.id),details={"code":item.validation_code,"activity_type":item.activity_type,"method_version":item.method_version})
    await db.commit();await db.refresh(item);return item
@router.get("",response_model=list[MethodValidationView])
async def list_validations(_:Annotated[User,Depends(require_permission("laboratory.methods.read"))],db:Annotated[AsyncSession,Depends(get_db)],status_filter:str|None=None,product_family:str|None=None):
    q=select(MethodValidation).order_by(MethodValidation.created_at.desc()).limit(500)
    if status_filter:
        if status_filter not in {"draft","approved","rejected","needs_action","superseded"}:raise HTTPException(422,"Invalid status filter")
        q=q.where(MethodValidation.status==status_filter)
    if product_family:q=q.where(MethodValidation.product_family==product_family.strip())
    return list((await db.scalars(q)).all())
@router.post("/{validation_id}/review",response_model=MethodValidationView)
async def review_validation(validation_id:int,payload:MethodValidationReview,actor:Annotated[User,Depends(require_permission("laboratory.methods.review"))],db:Annotated[AsyncSession,Depends(get_db)]):
    item=await db.get(MethodValidation,validation_id,with_for_update=True)
    if item is None:raise HTTPException(404,"Method validation record not found")
    if item.status!="draft":raise HTTPException(409,"Only draft method validation records can be reviewed")
    if actor.id==item.created_by:raise HTTPException(403,"Author cannot independently review the method validation")
    doc=await db.get(ControlledDocument,item.method_document_id,with_for_update=True)
    if doc is None or doc.status!="active" or doc.current_version!=item.method_version:raise HTTPException(409,"Method version changed; create a new validation record for the current controlled version")
    if payload.status=="approved" and not item.evidence_references:raise HTTPException(422,"Approval requires evidence references")
    item.status=payload.status;item.conclusion=payload.conclusion;item.reviewed_by=actor.id;item.reviewed_at=datetime.now(timezone.utc)
    await write_audit(db,actor_user_id=actor.id,action="laboratory.method_validation.review",entity_type="method_validation",entity_id=str(item.id),details={"status":item.status,"method_version":item.method_version})
    await db.commit();await db.refresh(item);return item
