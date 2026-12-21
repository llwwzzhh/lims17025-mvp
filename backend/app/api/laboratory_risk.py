"""Risk and opportunity register endpoints."""
from datetime import datetime, timedelta, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.laboratory_risk import LaboratoryRiskOpportunity, LaboratoryRiskOpportunityEvent
from app.schemas_laboratory_risk import RiskOpportunityCreate, RiskOpportunityReassignment, RiskOpportunityReview, RiskOpportunityView

router = APIRouter(prefix="/api/laboratory-risk-opportunities", tags=["laboratory risk and opportunities"])

async def _load_complete_risk_rows(db: AsyncSession, query, batch_size: int = 500):
    """Load all matching risk/opportunity register rows in bounded batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)



def _locked_risk_opportunity_query(record_id: int):
    return select(LaboratoryRiskOpportunity).where(LaboratoryRiskOpportunity.id == record_id).with_for_update()

def _validate_risk_opportunity_due_at(*, due_at: datetime | None, now: datetime) -> None:
    """Require planned action deadlines to be explicit future instants."""
    if due_at is None:
        return
    if due_at.tzinfo is None or due_at.utcoffset() is None:
        raise HTTPException(422, "风险/机遇措施期限必须包含时区")
    if due_at.astimezone(timezone.utc) <= now.astimezone(timezone.utc):
        raise HTTPException(422, "风险/机遇措施期限必须晚于当前时间")


def _validate_risk_opportunity_reviewer(*, created_by: int, owner_id: int, actor_id: int) -> None:
    """Require review by someone other than the creator and action owner."""
    if actor_id == created_by:
        raise HTTPException(403, "创建人不能独立审核本人记录")
    if actor_id == owner_id:
        raise HTTPException(403, "措施责任人不能独立审核本人措施")


def _validate_risk_opportunity_review(*, record_type: str, current_status: str,
                                      target_status: str, likelihood: int,
                                      impact: int, residual_likelihood: int,
                                      residual_impact: int) -> None:
    """Enforce lifecycle transitions and valid closure decisions."""
    allowed = {
        "identified": {"in_progress"},
        "in_progress": {"in_progress", "effective", "accepted", "ineffective"},
        "ineffective": {"in_progress"},
    }
    if target_status not in allowed.get(current_status, set()):
        raise HTTPException(409, "风险/机遇记录状态转换无效，请先完成当前措施阶段")
    if target_status == "accepted" and record_type != "opportunity":
        raise HTTPException(422, "只有机遇记录可以标记为已接受")
    if target_status == "effective" and residual_likelihood * residual_impact > likelihood * impact:
        raise HTTPException(422, "措施有效时残余风险分值不得高于初始分值")


def _overdue_risk_opportunities_query(at: datetime):
    """Find unresolved risk/opportunity actions whose target date has elapsed."""
    return (
        select(LaboratoryRiskOpportunity)
        .where(
            LaboratoryRiskOpportunity.status.in_({"identified", "in_progress", "ineffective"}),
            LaboratoryRiskOpportunity.due_at.is_not(None),
            LaboratoryRiskOpportunity.due_at < at,
        )
        .order_by(
            LaboratoryRiskOpportunity.due_at.asc(),
            LaboratoryRiskOpportunity.id.asc(),
        )
    )

@router.post("", response_model=RiskOpportunityView, status_code=201)
async def create_record(payload: RiskOpportunityCreate, actor: Annotated[User, Depends(require_permission("laboratory.risk.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    _validate_risk_opportunity_due_at(due_at=payload.due_at, now=datetime.now(timezone.utc))
    owner = await db.get(User, payload.owner_id, with_for_update=True)
    if owner is None or not owner.is_active:
        raise HTTPException(422, "责任人必须是有效的实验室用户")
    if await db.scalar(select(LaboratoryRiskOpportunity.id).where(LaboratoryRiskOpportunity.record_code == payload.record_code)):
        raise HTTPException(409, "风险/机遇编号已存在")
    item = LaboratoryRiskOpportunity(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "风险/机遇编号已存在") from exc
    db.add(LaboratoryRiskOpportunityEvent(
        risk_opportunity_id=item.id, event_type="created",
        details={"record_code": item.record_code, "record_type": item.record_type,
                 "initial_score": item.likelihood * item.impact},
        actor_id=actor.id,
    ))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.risk_opportunity.create", entity_type="laboratory_risk_opportunity", entity_id=str(item.id), details={"code": item.record_code, "type": item.record_type, "score": item.likelihood * item.impact})
    await db.commit()
    await db.refresh(item)
    return item

@router.get("/overdue")
async def list_overdue_risk_opportunities(
    _: Annotated[User, Depends(require_permission("laboratory.risk.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Return unresolved risk and opportunity actions past their target date."""
    items = await db.scalars(
        _overdue_risk_opportunities_query(datetime.now(timezone.utc)).limit(500)
    )
    return list(items.all())


@router.get("/overdue/paged")
async def list_overdue_risk_opportunities_paged(
    _: Annotated[User, Depends(require_permission("laboratory.risk.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Return every overdue action through bounded, stable pagination."""
    now = datetime.now(timezone.utc)
    filters = (
        LaboratoryRiskOpportunity.status.in_({"identified", "in_progress", "ineffective"}),
        LaboratoryRiskOpportunity.due_at.is_not(None),
        LaboratoryRiskOpportunity.due_at < now,
    )
    total = await db.scalar(select(func.count(LaboratoryRiskOpportunity.id)).where(*filters))
    items = await db.scalars(_overdue_risk_opportunities_query(now).offset(offset).limit(limit))
    rows = list(items.all())
    return {"items": rows, "total": total or 0, "limit": limit, "offset": offset,
            "has_more": offset + len(rows) < (total or 0)}



@router.get("/overdue/aging-summary")
async def overdue_risk_opportunity_aging_summary(
    _: Annotated[User, Depends(require_permission("laboratory.risk.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Aggregate overdue action aging for management review without loading full rows."""
    now = datetime.now(timezone.utc)
    active = (
        LaboratoryRiskOpportunity.status.in_({"identified", "in_progress", "ineffective"}),
        LaboratoryRiskOpportunity.due_at.is_not(None),
        LaboratoryRiskOpportunity.due_at < now,
    )
    seven_days_ago = now - timedelta(days=7)
    thirty_days_ago = now - timedelta(days=30)
    counts = {
        "1_to_7_days": await db.scalar(
            select(func.count(LaboratoryRiskOpportunity.id)).where(
                *active, LaboratoryRiskOpportunity.due_at >= seven_days_ago
            )
        ) or 0,
        "8_to_30_days": await db.scalar(
            select(func.count(LaboratoryRiskOpportunity.id)).where(
                *active, LaboratoryRiskOpportunity.due_at < seven_days_ago,
                LaboratoryRiskOpportunity.due_at >= thirty_days_ago,
            )
        ) or 0,
        "over_30_days": await db.scalar(
            select(func.count(LaboratoryRiskOpportunity.id)).where(
                *active, LaboratoryRiskOpportunity.due_at < thirty_days_ago
            )
        ) or 0,
    }
    by_owner_result = await db.execute(
        select(
            LaboratoryRiskOpportunity.owner_id,
            func.count(LaboratoryRiskOpportunity.id),
            func.min(LaboratoryRiskOpportunity.due_at),
        ).where(*active).group_by(LaboratoryRiskOpportunity.owner_id)
        .order_by(func.count(LaboratoryRiskOpportunity.id).desc(),
                  LaboratoryRiskOpportunity.owner_id.asc())
    )
    owner_counts = [
        {"owner_id": owner_id, "overdue_count": count, "oldest_due_at": oldest_due_at}
        for owner_id, count, oldest_due_at in by_owner_result.all()
    ]
    return {
        "as_of": now,
        "aging_buckets": counts,
        "total_overdue": sum(counts.values()),
        "by_owner": owner_counts,
        "management_review_input": True,
        "read_only": True,
    }


@router.get("/dashboard-summary")
async def risk_opportunity_dashboard_summary(
    _: Annotated[User, Depends(require_permission("laboratory.risk.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Return aggregate risk posture without truncating the register to its UI page size."""
    grouped = await db.execute(
        select(
            LaboratoryRiskOpportunity.record_type,
            LaboratoryRiskOpportunity.status,
            func.count(LaboratoryRiskOpportunity.id),
        ).group_by(
            LaboratoryRiskOpportunity.record_type,
            LaboratoryRiskOpportunity.status,
        )
    )
    by_type = {"risk": 0, "opportunity": 0}
    by_status = {
        "identified": 0, "in_progress": 0, "effective": 0,
        "accepted": 0, "ineffective": 0,
    }
    total = 0
    for record_type, status, count in grouped.all():
        total += count
        by_type[record_type] = by_type.get(record_type, 0) + count
        by_status[status] = by_status.get(status, 0) + count

    high_initial = await db.scalar(
        select(func.count(LaboratoryRiskOpportunity.id)).where(
            LaboratoryRiskOpportunity.record_type == "risk",
            LaboratoryRiskOpportunity.likelihood * LaboratoryRiskOpportunity.impact >= 15,
        )
    )
    high_residual = await db.scalar(
        select(func.count(LaboratoryRiskOpportunity.id)).where(
            LaboratoryRiskOpportunity.record_type == "risk",
            LaboratoryRiskOpportunity.residual_likelihood.is_not(None),
            LaboratoryRiskOpportunity.residual_impact.is_not(None),
            LaboratoryRiskOpportunity.residual_likelihood * LaboratoryRiskOpportunity.residual_impact >= 15,
        )
    )
    overdue = await db.scalar(
        select(func.count(LaboratoryRiskOpportunity.id)).where(
            LaboratoryRiskOpportunity.status.in_({"identified", "in_progress", "ineffective"}),
            LaboratoryRiskOpportunity.due_at.is_not(None),
            LaboratoryRiskOpportunity.due_at < datetime.now(timezone.utc),
        )
    )
    return {
        "total": total,
        "by_type": by_type,
        "by_status": by_status,
        "high_initial_risk_count": high_initial or 0,
        "high_residual_risk_count": high_residual or 0,
        "overdue_action_count": overdue or 0,
        "high_risk_threshold": 15,
        "read_only": True,
    }


@router.get("/paged")
async def list_records_paged(
    _: Annotated[User, Depends(require_permission("laboratory.risk.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    record_type: str | None = None,
    status_filter: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Return a stable page of the risk register with full result-count metadata."""
    filters = []
    if record_type:
        if record_type not in {"risk", "opportunity"}:
            raise HTTPException(422, "record_type 无效")
        filters.append(LaboratoryRiskOpportunity.record_type == record_type)
    if status_filter:
        if status_filter not in {"identified", "in_progress", "effective", "accepted", "ineffective"}:
            raise HTTPException(422, "status_filter 无效")
        filters.append(LaboratoryRiskOpportunity.status == status_filter)
    total = await db.scalar(
        select(func.count(LaboratoryRiskOpportunity.id)).where(*filters)
    )
    query = select(LaboratoryRiskOpportunity).where(*filters).order_by(
        LaboratoryRiskOpportunity.created_at.desc(),
        LaboratoryRiskOpportunity.id.desc(),
    ).offset(offset).limit(limit)
    items = list((await db.scalars(query)).all())
    return {
        "items": items,
        "total": total or 0,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < (total or 0),
    }


@router.get("", response_model=list[RiskOpportunityView])
async def list_records(_: Annotated[User, Depends(require_permission("laboratory.risk.read"))], db: Annotated[AsyncSession, Depends(get_db)], record_type: str | None = None, status_filter: str | None = None):
    query = select(LaboratoryRiskOpportunity).order_by(LaboratoryRiskOpportunity.created_at.desc(), LaboratoryRiskOpportunity.id.desc())
    if record_type:
        if record_type not in {"risk", "opportunity"}: raise HTTPException(422, "record_type 无效")
        query = query.where(LaboratoryRiskOpportunity.record_type == record_type)
    if status_filter:
        if status_filter not in {"identified", "in_progress", "effective", "accepted", "ineffective"}: raise HTTPException(422, "status_filter 无效")
        query = query.where(LaboratoryRiskOpportunity.status == status_filter)
    return await _load_complete_risk_rows(db, query)

@router.post("/{record_id}/reassign-owner", response_model=RiskOpportunityView)
async def reassign_risk_opportunity_owner(
    record_id: int,
    payload: RiskOpportunityReassignment,
    actor: Annotated[User, Depends(require_permission("laboratory.risk.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Reassign an open action to an active user and preserve immutable history."""
    item = await db.scalar(_locked_risk_opportunity_query(record_id))
    if item is None:
        raise HTTPException(404, "风险/机遇记录不存在")
    if item.status in {"effective", "accepted"}:
        raise HTTPException(409, "已完成的记录不可变更责任人")
    new_owner = await db.get(User, payload.owner_id, with_for_update=True)
    if new_owner is None or not new_owner.is_active:
        raise HTTPException(422, "新责任人必须是有效的实验室用户")
    previous_owner_id = item.owner_id
    if previous_owner_id == new_owner.id:
        raise HTTPException(422, "新责任人与当前责任人相同")
    item.owner_id = new_owner.id
    await db.flush()
    db.add(LaboratoryRiskOpportunityEvent(
        risk_opportunity_id=item.id, event_type="owner_reassigned",
        details={"from_owner_id": previous_owner_id, "to_owner_id": new_owner.id},
        actor_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id,
        action="laboratory.risk_opportunity.reassign_owner",
        entity_type="laboratory_risk_opportunity", entity_id=str(item.id),
        details={"from_owner_id": previous_owner_id, "to_owner_id": new_owner.id},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/{record_id}/review", response_model=RiskOpportunityView)
async def review_record(record_id: int, payload: RiskOpportunityReview, actor: Annotated[User, Depends(require_permission("laboratory.risk.review"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(_locked_risk_opportunity_query(record_id))
    if item is None: raise HTTPException(404, "记录不存在")
    _validate_risk_opportunity_reviewer(
        created_by=item.created_by, owner_id=item.owner_id, actor_id=actor.id,
    )
    owner = await db.get(User, item.owner_id, with_for_update=True)
    if owner is None or not owner.is_active:
        raise HTTPException(409, "措施责任人已失效，须先重新指定有效责任人")
    if item.status in {"effective", "accepted"}: raise HTTPException(409, "已完成的记录不可覆盖，请新建复评记录")
    _validate_risk_opportunity_review(
        record_type=item.record_type, current_status=item.status,
        target_status=payload.status, likelihood=item.likelihood, impact=item.impact,
        residual_likelihood=payload.residual_likelihood,
        residual_impact=payload.residual_impact,
    )
    previous_status = item.status
    item.status = payload.status
    item.residual_likelihood = payload.residual_likelihood
    item.residual_impact = payload.residual_impact
    item.effectiveness_evidence = payload.effectiveness_evidence
    item.reviewed_by = actor.id
    item.reviewed_at = datetime.now(timezone.utc)
    db.add(LaboratoryRiskOpportunityEvent(
        risk_opportunity_id=item.id, event_type="reviewed",
        details={"from_status": previous_status, "to_status": item.status,
                 "residual_likelihood": item.residual_likelihood,
                 "residual_impact": item.residual_impact,
                 "effectiveness_evidence": item.effectiveness_evidence},
        actor_id=actor.id,
    ))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.risk_opportunity.review", entity_type="laboratory_risk_opportunity", entity_id=str(item.id), details={"status": item.status, "residual_score": payload.residual_likelihood * payload.residual_impact})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/{record_id}/events")
async def list_record_events(
    record_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.risk.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Return a bounded, stable page of append-only risk history."""
    if await db.get(LaboratoryRiskOpportunity, record_id) is None:
        raise HTTPException(404, "风险/机遇记录不存在")
    base = select(LaboratoryRiskOpportunityEvent).where(
        LaboratoryRiskOpportunityEvent.risk_opportunity_id == record_id
    )
    total = await db.scalar(
        select(func.count(LaboratoryRiskOpportunityEvent.id)).where(
            LaboratoryRiskOpportunityEvent.risk_opportunity_id == record_id
        )
    )
    events = await db.scalars(
        base.order_by(
            LaboratoryRiskOpportunityEvent.created_at.asc(),
            LaboratoryRiskOpportunityEvent.id.asc(),
        ).offset(offset).limit(limit)
    )
    items = [{"id": e.id, "event_type": e.event_type, "details": e.details,
              "actor_id": e.actor_id, "created_at": e.created_at} for e in events]
    return {
        "items": items,
        "total": total or 0,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < (total or 0),
    }
