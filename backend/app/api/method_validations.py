"""Controlled method verification and validation workflow."""
from datetime import datetime,timezone
from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy import func,select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import ControlledDocument
from app.models.identity import User
from app.models.method_validation import MethodValidation
from app.schemas_method_validation import MethodValidationCreate,MethodValidationReview,MethodValidationView
router=APIRouter(prefix="/api/method-validations",tags=["method verification and validation"])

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




def _locked_method_validation_query(validation_id: int):
    return select(MethodValidation).where(
        MethodValidation.id == validation_id
    ).with_for_update()


def _locked_method_document_query(document_id: int):
    return select(ControlledDocument).where(
        ControlledDocument.id == document_id
    ).with_for_update()

def _method_validation_audit_details(item: MethodValidation, *, status: str | None = None,
                                     conclusion: str | None = None) -> dict:
    details = {
        "validation_code": item.validation_code,
        "method_document_id": item.method_document_id,
        "method_version": item.method_version,
        "activity_type": item.activity_type,
        "intended_use": item.intended_use,
        "product_family": item.product_family,
        "test_stage": item.test_stage,
        "characteristics": item.characteristics,
        "acceptance_criteria": item.acceptance_criteria,
        "protocol_reference": item.protocol_reference,
        "evidence_references": item.evidence_references,
    }
    if status is not None:
        details["status"] = status
    if conclusion is not None:
        details["conclusion"] = conclusion
    return details


@router.post("",response_model=MethodValidationView,status_code=201)
async def create_validation(payload:MethodValidationCreate,actor:Annotated[User,Depends(require_permission("laboratory.methods.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
    doc=await db.scalar(_locked_method_document_query(payload.method_document_id))
    if doc is None or doc.status!="active" or doc.current_version!=payload.method_version: raise HTTPException(409,"Record must reference the exact current active controlled method version")
    if await db.scalar(select(MethodValidation.id).where(MethodValidation.validation_code==payload.validation_code)): raise HTTPException(409,"Validation code already exists")
    item=MethodValidation(**payload.model_dump(),created_by=actor.id,status="draft")
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Validation code already exists") from exc
    await write_audit(db,actor_user_id=actor.id,action="laboratory.method_validation.create",entity_type="method_validation",entity_id=str(item.id),details=_method_validation_audit_details(item, status=item.status))
    await db.commit();await db.refresh(item);return item
@router.get("",response_model=list[MethodValidationView])
async def list_validations(_:Annotated[User,Depends(require_permission("laboratory.methods.read"))],db:Annotated[AsyncSession,Depends(get_db)],status_filter:str|None=None,product_family:str|None=None):
    q=select(MethodValidation).order_by(MethodValidation.created_at.desc(), MethodValidation.id.desc())
    if status_filter:
        if status_filter not in {"draft","approved","rejected","needs_action","superseded"}:raise HTTPException(422,"Invalid status filter")
        q=q.where(MethodValidation.status==status_filter)
    if product_family:q=q.where(MethodValidation.product_family==product_family.strip())
    return await _load_complete_register_rows(db, q)
@router.get("/paged")
async def list_validations_paged(
    _:Annotated[User,Depends(require_permission("laboratory.methods.read"))],
    db:Annotated[AsyncSession,Depends(get_db)],
    status_filter:str|None=None,
    product_family:str|None=None,
    limit:int=Query(100,ge=1,le=500),
    offset:int=Query(0,ge=0),
):
    filters=[]
    if status_filter:
        if status_filter not in {"draft","approved","rejected","needs_action","superseded"}:
            raise HTTPException(422,"Invalid status filter")
        filters.append(MethodValidation.status==status_filter)
    if product_family:
        filters.append(MethodValidation.product_family==product_family.strip())
    total=await db.scalar(select(func.count(MethodValidation.id)).where(*filters))
    items=list((await db.scalars(select(MethodValidation).where(*filters).order_by(
        MethodValidation.created_at.desc(),MethodValidation.id.desc()
    ).offset(offset).limit(limit))).all())
    return {"items":items,"total":total or 0,"limit":limit,"offset":offset,
            "has_more":offset+len(items)<(total or 0)}
@router.post("/{validation_id}/review",response_model=MethodValidationView)
async def review_validation(validation_id:int,payload:MethodValidationReview,actor:Annotated[User,Depends(require_permission("laboratory.methods.review"))],db:Annotated[AsyncSession,Depends(get_db)]):
    item=await db.scalar(_locked_method_validation_query(validation_id))
    if item is None:raise HTTPException(404,"Method validation record not found")
    if item.status!="draft":raise HTTPException(409,"Only draft method validation records can be reviewed")
    if actor.id==item.created_by:raise HTTPException(403,"Author cannot independently review the method validation")
    doc=await db.scalar(_locked_method_document_query(item.method_document_id))
    if doc is None or doc.status!="active" or doc.current_version!=item.method_version:raise HTTPException(409,"Method version changed; create a new validation record for the current controlled version")
    if payload.status=="approved" and not item.evidence_references:raise HTTPException(422,"Approval requires evidence references")
    item.status=payload.status;item.conclusion=payload.conclusion;item.reviewed_by=actor.id;item.reviewed_at=datetime.now(timezone.utc)
    await write_audit(db,actor_user_id=actor.id,action="laboratory.method_validation.review",entity_type="method_validation",entity_id=str(item.id),details=_method_validation_audit_details(item, status=item.status, conclusion=item.conclusion))
    await db.commit();await db.refresh(item);return item
