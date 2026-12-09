"""Convert qualifying internal audit findings into traceable nonconformities."""
from datetime import datetime,timezone
from typing import Annotated
from fastapi import APIRouter,Depends,HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.quality_management import InternalAudit
from app.models.quality import Nonconformity,NonconformityEvent
from app.models.audit_finding_links import AuditFindingNonconformityLink
from app.schemas_audit_finding_links import AuditFindingConvert,AuditFindingLinkView
router=APIRouter(prefix="/api/quality-management/internal-audits",tags=["audit finding CAPA traceability"])

def _locked_internal_audit_query(audit_id:int):
 return select(InternalAudit).where(InternalAudit.id==audit_id).with_for_update()

def _validate_audit_finding_due_at(due_at:datetime, *, now:datetime|None=None)->None:
 if due_at.tzinfo is None or due_at.utcoffset() is None:
  raise HTTPException(422,"NC corrective-action due date must include a valid timezone")
 current=now or datetime.now(timezone.utc)
 if current.tzinfo is None or current.utcoffset() is None:
  raise ValueError("Validation clock must be timezone-aware")
 due=due_at.astimezone(timezone.utc)
 current=current.astimezone(timezone.utc)
 if due<=current:
  raise HTTPException(422,"NC corrective-action due date must be in the future")
def _resolve_audit_finding(findings:list[dict], finding_code:str):
 normalized=finding_code.strip().casefold()
 for finding in findings:
  stored_code=finding.get("finding_code")
  if isinstance(stored_code,str) and stored_code.strip().casefold()==normalized:
   return finding,stored_code.strip()
 return None,None

@router.post("/{audit_id}/findings/{finding_code}/convert",response_model=AuditFindingLinkView,status_code=201)
async def convert_finding(audit_id:int,finding_code:str,payload:AuditFindingConvert,actor:Annotated[User,Depends(require_permission("nonconformities.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
 finding_code=finding_code.strip()
 if not finding_code:raise HTTPException(422,"Finding code cannot be blank")
 audit=await db.scalar(_locked_internal_audit_query(audit_id))
 if audit is None:raise HTTPException(404,"Internal audit not found")
 if audit.status not in {"completed","approved"}:raise HTTPException(409,"Audit must be completed before a finding can become an NC")
 finding,finding_code=_resolve_audit_finding(audit.findings or [],finding_code)
 if finding is None:raise HTTPException(404,"Finding code not found in this audit")
 if finding.get("classification") not in {"minor_nc","major_nc"}:raise HTTPException(422,"Only minor_nc or major_nc findings can be converted to a nonconformity")
 if await db.scalar(select(AuditFindingNonconformityLink.id).where(AuditFindingNonconformityLink.audit_id==audit_id,AuditFindingNonconformityLink.finding_code==finding_code)):raise HTTPException(409,"Finding already has a linked nonconformity")
 owner=await db.get(User,payload.owner_id,with_for_update=True)
 if owner is None or not owner.is_active:raise HTTPException(422,"NC owner must be an active user")
 _validate_audit_finding_due_at(payload.due_at)
 if await db.scalar(select(Nonconformity.id).where(Nonconformity.nc_code==payload.nc_code)):raise HTTPException(409,"NC code already exists")
 title=f"内部审核发现项：{finding_code} — {str(finding.get('description',''))[:160]}"
 description="审核准则："+str(finding.get("requirement",""))+"\n客观证据："+str(finding.get("objective_evidence",""))+"\n发现描述："+str(finding.get("description",""))
 nc=Nonconformity(nc_code=payload.nc_code,title=title,description=description,source="internal_audit",risk_level=payload.risk_level,risk_assessment=payload.risk_assessment,immediate_action=payload.immediate_action,owner_id=owner.id,due_at=payload.due_at,created_by=actor.id,status="open")
 db.add(nc)
 try:
  await db.flush()
 except IntegrityError as exc:
  await db.rollback()
  raise HTTPException(409,"NC code already exists or conflicts with another audit conversion") from exc
 db.add(NonconformityEvent(nonconformity_id=nc.id,event_type="created_from_internal_audit",details={"audit_id":audit.id,"audit_code":audit.audit_code,"finding_code":finding_code,"classification":finding["classification"],"requirement":finding.get("requirement"),"objective_evidence":finding.get("objective_evidence")},actor_id=actor.id))
 link=AuditFindingNonconformityLink(audit_id=audit.id,finding_code=finding_code,nonconformity_id=nc.id,linked_by=actor.id)
 db.add(link);await db.flush()
 await write_audit(db,actor_user_id=actor.id,action="quality.audit_finding.convert_to_nc",entity_type="nonconformity",entity_id=str(nc.id),details={"audit_id":audit.id,"finding_code":finding_code,"nc_code":nc.nc_code})
 await db.commit();await db.refresh(link);return link
@router.get("/{audit_id}/finding-links",response_model=list[AuditFindingLinkView])
async def list_finding_links(audit_id:int,_:Annotated[User,Depends(require_permission("laboratory.audit.read"))],db:Annotated[AsyncSession,Depends(get_db)]):
 if await db.get(InternalAudit,audit_id) is None:raise HTTPException(404,"Internal audit not found")
 return list((await db.scalars(select(AuditFindingNonconformityLink).where(AuditFindingNonconformityLink.audit_id==audit_id).order_by(AuditFindingNonconformityLink.id))).all())
