"""Management review action execution and immutable event history."""
from datetime import datetime, timedelta, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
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

async def _load_complete_management_action_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read the complete action register in bounded, stable batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)


def _locked_management_review_query(review_id: int):
    return select(ManagementReview).where(ManagementReview.id == review_id).with_for_update()

def _locked_management_review_action_query(action_id: int):
    return select(ManagementReviewAction).where(ManagementReviewAction.id == action_id).with_for_update()

def _build_management_review_action_traceability(action: ManagementReviewAction, events: list[ManagementReviewActionEvent]) -> dict:
    """Reconcile current action state with its immutable event history."""
    ordered = sorted(events, key=lambda item: (item.created_at, item.id))
    warnings: list[str] = []
    created_events = [item for item in ordered if item.event_type == "created"]
    status_events = [item for item in ordered if item.event_type == "status_changed"]
    if len(created_events) != 1:
        warnings.append("created_event_missing_or_duplicated")
    if not ordered or ordered[0].event_type != "created":
        warnings.append("creation_not_first_event")
    latest_status = status_events[-1] if status_events else None
    expected_status = latest_status.details.get("to") if latest_status else (
        "open" if len(created_events) == 1 else None
    )
    if expected_status != action.status:
        warnings.append("current_status_differs_from_event_history")
    if action.status == "completed":
        if latest_status is None or latest_status.details.get("evidence") != action.completion_evidence:
            warnings.append("completion_evidence_differs_from_event_history")
    elif action.status == "cancelled":
        if latest_status is None or not isinstance(latest_status.details.get("cancellation_reason"), str):
            warnings.append("cancellation_reason_missing_from_event_history")
    return {
        "action_id": action.id,
        "action_code": action.action_code,
        "review_id": action.review_id,
        "owner_id": action.owner_id,
        "due_at": action.due_at,
        "status": action.status,
        "completion_evidence": action.completion_evidence,
        "event_count": len(ordered),
        "events": [
            {
                "id": item.id,
                "event_type": item.event_type,
                "details": item.details,
                "actor_id": item.actor_id,
                "created_at": item.created_at,
            }
            for item in ordered
        ],
        "traceability_status": "attention_required" if warnings else "consistent",
        "warnings": warnings,
    }


def _management_review_action_page_query(*, limit: int, offset: int, review_id: int | None = None, status_filter: str | None = None):
    query = select(ManagementReviewAction)
    count_query = select(func.count(ManagementReviewAction.id))
    if review_id is not None:
        query = query.where(ManagementReviewAction.review_id == review_id)
        count_query = count_query.where(ManagementReviewAction.review_id == review_id)
    if status_filter is not None:
        query = query.where(ManagementReviewAction.status == status_filter)
        count_query = count_query.where(ManagementReviewAction.status == status_filter)
    return (
        query.order_by(ManagementReviewAction.due_at.asc(), ManagementReviewAction.id.asc()).limit(limit).offset(offset),
        count_query,
    )


def _management_review_action_overdue_page_query(at: datetime, *, limit: int, offset: int):
    base = select(ManagementReviewAction).where(
        ManagementReviewAction.status.in_({"open", "in_progress"}),
        ManagementReviewAction.due_at < at,
    )
    count_query = select(func.count(ManagementReviewAction.id)).where(
        ManagementReviewAction.status.in_({"open", "in_progress"}),
        ManagementReviewAction.due_at < at,
    )
    return (
        base.order_by(ManagementReviewAction.due_at.asc(), ManagementReviewAction.id.asc()).limit(limit).offset(offset),
        count_query,
    )


def _management_review_action_status_summary_query():
    """Aggregate action counts by lifecycle state without loading action rows."""
    return (
        select(ManagementReviewAction.status, func.count(ManagementReviewAction.id))
        .group_by(ManagementReviewAction.status)
        .order_by(ManagementReviewAction.status.asc())
    )


def _management_review_action_overdue_owner_query(at: datetime):
    """Aggregate overdue open actions by owner for management oversight."""
    return (
        select(
            ManagementReviewAction.owner_id,
            func.count(ManagementReviewAction.id),
            func.min(ManagementReviewAction.due_at),
        )
        .where(
            ManagementReviewAction.status.in_({"open", "in_progress"}),
            ManagementReviewAction.due_at < at,
        )
        .group_by(ManagementReviewAction.owner_id)
        .order_by(ManagementReviewAction.owner_id.asc())
    )


def _management_review_action_due_soon_query(at: datetime, until: datetime):
    return select(func.count(ManagementReviewAction.id)).where(
        ManagementReviewAction.status.in_({"open", "in_progress"}),
        ManagementReviewAction.due_at >= at,
        ManagementReviewAction.due_at <= until,
    )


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

@router.get("/by-review/{review_id}/traceability")
async def management_review_action_traceability(
    review_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    """Reconcile each review action with its immutable creation and status events."""
    review = await db.get(ManagementReview, review_id)
    if review is None:
        raise HTTPException(404, "Management review not found")
    page_query = (
        select(ManagementReviewAction)
        .where(ManagementReviewAction.review_id == review_id)
        .order_by(ManagementReviewAction.due_at.asc(), ManagementReviewAction.id.asc())
        .limit(limit).offset(offset)
    )
    count_query = select(func.count(ManagementReviewAction.id)).where(
        ManagementReviewAction.review_id == review_id
    )
    actions = list((await db.scalars(page_query)).all())
    total = int(await db.scalar(count_query) or 0)
    action_ids = [item.id for item in actions]
    event_rows = []
    if action_ids:
        event_rows = list((await db.scalars(
            select(ManagementReviewActionEvent)
            .where(ManagementReviewActionEvent.action_id.in_(action_ids))
            .order_by(ManagementReviewActionEvent.created_at.asc(), ManagementReviewActionEvent.id.asc())
        )).all())
    events_by_action: dict[int, list[ManagementReviewActionEvent]] = {}
    for item in event_rows:
        events_by_action.setdefault(item.action_id, []).append(item)
    traceability = [
        _build_management_review_action_traceability(item, events_by_action.get(item.id, []))
        for item in actions
    ]
    attention_count = sum(item["traceability_status"] == "attention_required" for item in traceability)
    return {
        "review_id": review_id,
        "review_code": review.review_code,
        "review_status": review.status,
        "items": traceability,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(actions) < total,
        "attention_required_count": attention_count,
        "read_only": True,
    }


@router.get("/paged")
async def list_actions_paged(
    _: Annotated[User, Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    review_id: int | None = Query(default=None, gt=0),
    status_filter: str | None = Query(default=None, pattern="^(open|in_progress|completed|cancelled)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    """Return a stable page of management-review actions with an aggregate total."""
    page_query, count_query = _management_review_action_page_query(
        limit=limit, offset=offset, review_id=review_id, status_filter=status_filter
    )
    items = list((await db.scalars(page_query)).all())
    total = int(await db.scalar(count_query) or 0)
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


@router.get("/overdue/paged")
async def list_overdue_actions_paged(
    _: Annotated[User, Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    """Return a stable page of overdue open actions and the full overdue total."""
    page_query, count_query = _management_review_action_overdue_page_query(
        datetime.now(timezone.utc), limit=limit, offset=offset
    )
    items = list((await db.scalars(page_query)).all())
    total = int(await db.scalar(count_query) or 0)
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


@router.get("/oversight-summary")
async def management_review_action_oversight_summary(
    _: Annotated[User, Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Provide aggregate, read-only management-review follow-up indicators."""
    now = datetime.now(timezone.utc)
    status_rows = (await db.execute(_management_review_action_status_summary_query())).all()
    status_counts = {status: int(count) for status, count in status_rows}
    overdue_owners = (await db.execute(_management_review_action_overdue_owner_query(now))).all()
    due_soon = await db.scalar(_management_review_action_due_soon_query(
        now, now + timedelta(days=30)
    ))
    overdue_by_owner = [
        {
            "owner_id": owner_id,
            "overdue_count": int(count),
            "oldest_due_at": oldest_due_at,
        }
        for owner_id, count, oldest_due_at in overdue_owners
    ]
    return {
        "as_of": now,
        "total_actions": sum(status_counts.values()),
        "status_counts": status_counts,
        "overdue_count": sum(item["overdue_count"] for item in overdue_by_owner),
        "due_within_30_days": int(due_soon or 0),
        "overdue_by_owner": overdue_by_owner,
        "read_only": True,
        "management_review_input": True,
    }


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
    q=select(ManagementReviewAction).order_by(ManagementReviewAction.due_at.asc(), ManagementReviewAction.id.asc())
    if review_id is not None:q=q.where(ManagementReviewAction.review_id==review_id)
    return await _load_complete_management_action_rows(db, q)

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
