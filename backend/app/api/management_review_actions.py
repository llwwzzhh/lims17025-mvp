"""Management review action execution and immutable event history."""
from datetime import datetime, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.quality_management import ManagementReview
from app.models.management_review_actions import ManagementReviewAction, ManagementReviewActionEvent
from app.schemas_management_review_actions import ManagementReviewActionCreate, ManagementReviewActionUpdate, ManagementReviewActionView

router=APIRouter(prefix="/api/quality-management/actions",tags=["management review action tracking"])

def _locked_management_review_query(review_id: int):
    return select(ManagementReview).where(ManagementReview.id == review_id).with_for_update()

def _locked_management_review_action_query(action_id: int):
    return select(ManagementReviewAction).where(ManagementReviewAction.id == action_id).with_for_update()

def _overdue_management_review_actions_query(at: datetime):
    """Return open actions past their due date in a stable, reviewable order."""
    return (
        select(ManagementReviewAction)
        .where(
            ManagementReviewAction.status.in_({"open", "in_progress"}),
            ManagementReviewAction.due_at < at,
        )
        .order_by(ManagementReviewAction.due_at.asc(), ManagementReviewAction.id.asc())
        .limit(500)
    )

def _validate_management_review_action_transition(current_status: str, requested_status: str) -> None:
    """Enforce the action lifecycle; closed actions cannot be reopened or skipped."""
    allowed = {
        "open": {"in_progress", "cancelled"},
        "in_progress": {"completed", "cancelled"},
    }
    if requested_status not in allowed.get(current_status, set()):
        raise HTTPException(409, f"Invalid management review action transition: {current_status} -> {requested_status}")


async def _validate_management_review_action_owner_active(db: AsyncSession, owner_id: int) -> None:
    """Require an active assigned owner while an action is being executed."""
    owner = await db.get(User, owner_id, with_for_update=True)
    if owner is None or not owner.is_active:
        raise HTTPException(409, f"Management review action owner {owner_id} is no longer active")


def _validate_management_review_action_due_at(due_at: datetime, *, now: datetime | None = None) -> None:
    if due_at.tzinfo is None or due_at.utcoffset() is None:
        raise HTTPException(422, "Management review action due_at must include a valid timezone")
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if due_at.astimezone(timezone.utc) <= current:
        raise HTTPException(422, "Management review action due_at must be in the future")


@router.post("",response_model=ManagementReviewActionView,status_code=201)
async def create_action(payload:ManagementReviewActionCreate,actor:Annotated[User,Depends(require_permission("laboratory.management_review.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
    review=await db.scalar(_locked_management_review_query(payload.review_id))
    if review is None or review.status!="approved":
        raise HTTPException(409,"Action must belong to an approved management review")
    owner=await db.get(User,payload.owner_id,with_for_update=True)
    if owner is None or not owner.is_active: raise HTTPException(422,"Action owner must be an active user")
    _validate_management_review_action_due_at(payload.due_at)
    if await db.scalar(select(ManagementReviewAction.id).where(ManagementReviewAction.action_code==payload.action_code)):
        raise HTTPException(409,"Action code already exists")
    item=ManagementReviewAction(**payload.model_dump(),created_by=actor.id)
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409,"Action code already exists") from exc
    db.add(ManagementReviewActionEvent(action_id=item.id,event_type="created",details={"review_id":review.id,"owner_id":owner.id,"due_at":payload.due_at.isoformat()},actor_id=actor.id))
    await write_audit(db,actor_user_id=actor.id,action="quality.management_review.action.create",entity_type="management_review_action",entity_id=str(item.id),details={"action_code":item.action_code})
    await db.commit(); await db.refresh(item); return item

@router.get("/overdue",response_model=list[ManagementReviewActionView])
async def list_overdue_actions(
    _: Annotated[User,Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession,Depends(get_db)],
):
    """Expose overdue management-review actions for routine quality follow-up."""
    return list((await db.scalars(
        _overdue_management_review_actions_query(datetime.now(timezone.utc))
    )).all())


@router.get("",response_model=list[ManagementReviewActionView])
async def list_actions(_:Annotated[User,Depends(require_permission("laboratory.management_review.read"))],db:Annotated[AsyncSession,Depends(get_db)],review_id:int|None=None):
    q=select(ManagementReviewAction).order_by(ManagementReviewAction.due_at.asc()).limit(500)
    if review_id is not None:q=q.where(ManagementReviewAction.review_id==review_id)
    return list((await db.scalars(q)).all())

@router.post("/{action_id}/update",response_model=ManagementReviewActionView)
async def update_action(action_id:int,payload:ManagementReviewActionUpdate,actor:Annotated[User,Depends(require_permission("laboratory.management_review.manage"))],db:Annotated[AsyncSession,Depends(get_db)]):
    candidate=await db.get(ManagementReviewAction,action_id)
    if candidate is None: raise HTTPException(404,"Action not found")
    review=await db.scalar(_locked_management_review_query(candidate.review_id))
    if review is None or review.status!="approved":
        raise HTTPException(409,"Only actions belonging to an approved management review may be updated")
    item=await db.scalar(_locked_management_review_action_query(action_id))
    if item is None or item.review_id!=review.id:
        raise HTTPException(409,"Management review action relationship changed during update")
    _validate_management_review_action_transition(item.status, payload.status)
    if payload.status != "cancelled":
        await _validate_management_review_action_owner_active(db, item.owner_id)
    if actor.id!=item.owner_id and not any("*" in (r.permissions or []) for r in actor.roles): raise HTTPException(403,"Only the assigned owner or system administrator may update this action")
    if payload.status=="completed" and not payload.completion_evidence.strip(): raise HTTPException(422,"Completion evidence is required")
    previous=item.status
    item.status=payload.status; item.completion_evidence=(payload.completion_evidence or "").strip() or None; item.updated_at=datetime.now(timezone.utc)
    db.add(ManagementReviewActionEvent(action_id=item.id,event_type="status_changed",details={"from":previous,"to":item.status,"evidence":item.completion_evidence,"cancellation_reason":payload.cancellation_reason},actor_id=actor.id))
    await write_audit(db,actor_user_id=actor.id,action="quality.management_review.action.update",entity_type="management_review_action",entity_id=str(item.id),details={"from":previous,"to":item.status,"completion_evidence":item.completion_evidence,"cancellation_reason":payload.cancellation_reason})
    await db.commit(); await db.refresh(item); return item

@router.get("/{action_id}/events")
async def list_action_events(action_id:int,_:Annotated[User,Depends(require_permission("laboratory.management_review.read"))],db:Annotated[AsyncSession,Depends(get_db)]):
    if await db.get(ManagementReviewAction,action_id) is None: raise HTTPException(404,"Action not found")
    events=await db.scalars(select(ManagementReviewActionEvent).where(ManagementReviewActionEvent.action_id==action_id).order_by(ManagementReviewActionEvent.created_at.asc()))
    return [{"id":e.id,"event_type":e.event_type,"details":e.details,"actor_id":e.actor_id,"created_at":e.created_at} for e in events]
