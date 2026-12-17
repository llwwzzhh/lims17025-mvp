"""Measurement uncertainty assessment and independent approval."""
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
from app.models.core import ControlledDocument
from app.models.method_validation import MethodValidation
from app.models.measurement_uncertainty import MeasurementUncertaintyAssessment
from app.schemas_measurement_uncertainty import UncertaintyCreate,UncertaintyReview,UncertaintyView
router=APIRouter(prefix="/api/measurement-uncertainty",tags=["measurement uncertainty"])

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



def _locked_method_document_query(document_id: int):
    return select(ControlledDocument).where(
        ControlledDocument.id == document_id
    ).with_for_update()


def _validate_current_method_version(*, method, document) -> None:
    if (document is None or document.status != "active"
            or document.current_version != method.method_version):
        raise HTTPException(409, "Method validation is not for the current active controlled document version")


def _locked_method_validation_query(validation_id: int):
    """Serialize uncertainty lifecycle changes with the approved method record."""
    return select(MethodValidation).where(
        MethodValidation.id == validation_id
    ).with_for_update()

def _uncertainty_audit_details(item: MeasurementUncertaintyAssessment, *,
                               status: str | None = None,
                               conclusion: str | None = None) -> dict:
    details = {
        "assessment_code": item.assessment_code,
        "method_validation_id": item.method_validation_id,
        "measurand": item.measurand,
        "measurement_range": item.measurement_range,
        "unit": item.unit,
        "budget_components": item.budget_components,
        "combined_standard_uncertainty": item.combined_standard_uncertainty,
        "coverage_factor": item.coverage_factor,
        "expanded_uncertainty": item.expanded_uncertainty,
        "effective_degrees_of_freedom": item.effective_degrees_of_freedom,
        "confidence_level": item.confidence_level,
        "decision_rule": item.decision_rule,
    }
    if status is not None:
        details["status"] = status
    if conclusion is not None:
        details["conclusion"] = conclusion
    return details


@router.post("",response_model=UncertaintyView,status_code=201)
async def create_assessment(payload:UncertaintyCreate,actor:Annotated[User,Depends(require_permission("laboratory.uncertainty.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
 method=await db.scalar(_locked_method_validation_query(payload.method_validation_id))
 if method is None or method.status!="approved":raise HTTPException(409,"Uncertainty assessment requires an approved method validation record")
 method_document=await db.scalar(_locked_method_document_query(method.method_document_id))
 _validate_current_method_version(method=method,document=method_document)
 if await db.scalar(select(MeasurementUncertaintyAssessment.id).where(MeasurementUncertaintyAssessment.assessment_code==payload.assessment_code)):raise HTTPException(409,"Assessment code already exists")
 item=MeasurementUncertaintyAssessment(**payload.model_dump(),created_by=actor.id,status="draft")
 db.add(item)
 try:
  await db.flush()
 except IntegrityError as exc:
  await db.rollback()
  raise HTTPException(409,"Assessment code already exists") from exc
 await write_audit(db,actor_user_id=actor.id,action="laboratory.uncertainty.create",entity_type="measurement_uncertainty",entity_id=str(item.id),details=_uncertainty_audit_details(item, status=item.status))
 await db.commit();await db.refresh(item);return item
@router.get("",response_model=list[UncertaintyView])
async def list_assessments(_:Annotated[User,Depends(require_permission("laboratory.uncertainty.read"))],db:Annotated[AsyncSession,Depends(get_db)]):
 return await _load_complete_register_rows(db, select(MeasurementUncertaintyAssessment).order_by(MeasurementUncertaintyAssessment.created_at.desc(), MeasurementUncertaintyAssessment.id.desc()))
@router.get("/paged")
async def list_assessments_paged(
    _:Annotated[User,Depends(require_permission("laboratory.uncertainty.read"))],
    db:Annotated[AsyncSession,Depends(get_db)],
    limit:int=Query(100,ge=1,le=500),
    offset:int=Query(0,ge=0),
):
    total=await db.scalar(select(func.count(MeasurementUncertaintyAssessment.id)))
    items=list((await db.scalars(select(MeasurementUncertaintyAssessment).order_by(
        MeasurementUncertaintyAssessment.created_at.desc(),MeasurementUncertaintyAssessment.id.desc()
    ).offset(offset).limit(limit))).all())
    return {"items":items,"total":total or 0,"limit":limit,"offset":offset,
            "has_more":offset+len(items)<(total or 0)}
@router.post("/{assessment_id}/review",response_model=UncertaintyView)
async def review_assessment(assessment_id:int,payload:UncertaintyReview,actor:Annotated[User,Depends(require_permission("laboratory.uncertainty.review"))],db:Annotated[AsyncSession,Depends(get_db)]):
 item=await db.get(MeasurementUncertaintyAssessment,assessment_id,with_for_update=True)
 if item is None:raise HTTPException(404,"Assessment not found")
 if item.status!="draft":raise HTTPException(409,"Only draft uncertainty assessments can be reviewed")
 if actor.id==item.created_by:raise HTTPException(403,"Author cannot independently approve own uncertainty assessment")
 method=await db.scalar(_locked_method_validation_query(item.method_validation_id))
 if method is None or method.status!="approved":raise HTTPException(409,"Underlying method validation is no longer approved")
 method_document=await db.scalar(_locked_method_document_query(method.method_document_id))
 _validate_current_method_version(method=method,document=method_document)
 item.status=payload.status;item.conclusion=payload.conclusion;item.reviewed_by=actor.id;item.reviewed_at=datetime.now(timezone.utc)
 await write_audit(db,actor_user_id=actor.id,action="laboratory.uncertainty.review",entity_type="measurement_uncertainty",entity_id=str(item.id),details=_uncertainty_audit_details(item, status=item.status, conclusion=item.conclusion))
 await db.commit();await db.refresh(item);return item
