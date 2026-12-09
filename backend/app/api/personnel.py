"""Personnel competence and authorization endpoints."""
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.personnel import PersonnelAuthorization, PersonnelCompetenceAssessment
from app.schemas_personnel import AuthorizationCreate, AuthorizationView, CompetenceAssessmentCreate, CompetenceAssessmentView

router = APIRouter(prefix="/api/personnel-authorizations", tags=["personnel competence"])


def _latest_competence_assessment_query(*, user_id: int, test_type: str, method_code: str):
    """Select the latest competence evidence while serializing authorization decisions."""
    return (
        select(PersonnelCompetenceAssessment)
        .where(
            PersonnelCompetenceAssessment.user_id == user_id,
            PersonnelCompetenceAssessment.test_type == test_type,
            PersonnelCompetenceAssessment.method_code == method_code,
        )
        .order_by(PersonnelCompetenceAssessment.assessed_at.desc(), PersonnelCompetenceAssessment.id.desc())
        .limit(1)
        .with_for_update()
    )

def _current_authorizations_query(*, user_id: int, test_type: str, method_code: str, at: datetime):
    """Lock effective authorizations in a deterministic order for controlled-work checks."""
    return select(PersonnelAuthorization).where(
        PersonnelAuthorization.user_id == user_id,
        PersonnelAuthorization.test_type == test_type,
        PersonnelAuthorization.method_code == method_code,
        PersonnelAuthorization.status == "active",
        PersonnelAuthorization.valid_from <= at,
        (PersonnelAuthorization.valid_until.is_(None) | (PersonnelAuthorization.valid_until > at)),
    ).order_by(
        PersonnelAuthorization.valid_from.desc(), PersonnelAuthorization.id.desc()
    ).with_for_update()



def _authorization_expiry_query(*, now: datetime, cutoff: datetime):
    """Return active-person authorizations that have expired or expire by the cutoff."""
    return (
        select(PersonnelAuthorization)
        .join(User, User.id == PersonnelAuthorization.user_id)
        .where(
            User.is_active.is_(True),
            PersonnelAuthorization.status == "active",
            PersonnelAuthorization.valid_until.is_not(None),
            PersonnelAuthorization.valid_until <= cutoff,
            PersonnelAuthorization.valid_from <= now,
        )
        .order_by(
            PersonnelAuthorization.valid_until.asc(),
            PersonnelAuthorization.user_id.asc(),
            PersonnelAuthorization.id.asc(),
        )
        .limit(500)
    )


def _competence_review_due_query(*, at: datetime):
    """Return only the latest assessment per active person/method when review is due."""
    newer = aliased(PersonnelCompetenceAssessment)
    newer_exists = (
        select(newer.id)
        .where(
            newer.user_id == PersonnelCompetenceAssessment.user_id,
            newer.test_type == PersonnelCompetenceAssessment.test_type,
            newer.method_code == PersonnelCompetenceAssessment.method_code,
            or_(
                newer.assessed_at > PersonnelCompetenceAssessment.assessed_at,
                and_(
                    newer.assessed_at == PersonnelCompetenceAssessment.assessed_at,
                    newer.id > PersonnelCompetenceAssessment.id,
                ),
            ),
        )
        .exists()
    )
    return (
        select(PersonnelCompetenceAssessment)
        .join(User, User.id == PersonnelCompetenceAssessment.user_id)
        .where(
            User.is_active.is_(True),
            PersonnelCompetenceAssessment.review_due_at.is_not(None),
            PersonnelCompetenceAssessment.review_due_at <= at,
            ~newer_exists,
        )
        .order_by(
            PersonnelCompetenceAssessment.review_due_at.asc(),
            PersonnelCompetenceAssessment.user_id.asc(),
            PersonnelCompetenceAssessment.id.asc(),
        )
        .limit(500)
    )


def _overlapping_active_authorization_query(*, user_id: int, test_type: str, method_code: str, valid_from: datetime, valid_until: datetime | None):
    """Find an active authorization whose effective period overlaps the proposed period."""
    conditions = [
        PersonnelAuthorization.user_id == user_id,
        PersonnelAuthorization.test_type == test_type,
        PersonnelAuthorization.method_code == method_code,
        PersonnelAuthorization.status == "active",
        (PersonnelAuthorization.valid_until.is_(None) | (PersonnelAuthorization.valid_until > valid_from)),
    ]
    if valid_until is not None:
        conditions.append(PersonnelAuthorization.valid_from < valid_until)
    return select(PersonnelAuthorization).where(*conditions).order_by(
        PersonnelAuthorization.valid_from, PersonnelAuthorization.id
    ).with_for_update()


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _normalized_authorization_period(valid_from: datetime, valid_until: datetime | None) -> tuple[datetime, datetime | None]:
    """Normalize persisted authorization boundaries, not just comparison copies."""
    return _as_utc(valid_from), _as_utc(valid_until) if valid_until is not None else None


def _authorization_and_assessment_are_current(
    *, authorization: PersonnelAuthorization,
    assessment: PersonnelCompetenceAssessment | None,
    at: datetime,
) -> bool:
    now = _as_utc(at)
    valid_from = _as_utc(authorization.valid_from)
    valid_until = _as_utc(authorization.valid_until) if authorization.valid_until is not None else None
    if authorization.status != "active" or valid_from > now or (valid_until is not None and valid_until <= now):
        return False
    if assessment is None or assessment.outcome != "competent":
        return False
    assessed_at = _as_utc(assessment.assessed_at)
    review_due = _as_utc(assessment.review_due_at) if assessment.review_due_at is not None else None
    return assessed_at <= now and assessed_at <= valid_from and (review_due is None or review_due > now)


def _personnel_authorization_audit_snapshot(item: PersonnelAuthorization) -> dict:
    return {
        "authorization_id": item.id,
        "user_id": item.user_id,
        "test_type": item.test_type,
        "method_code": item.method_code,
        "scope_description": item.scope_description,
        "status": item.status,
        "valid_from": item.valid_from.isoformat() if item.valid_from else None,
        "valid_until": item.valid_until.isoformat() if item.valid_until else None,
        "authorized_by": item.authorized_by,
        "evidence_reference": item.evidence_reference,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


def _personnel_competence_audit_snapshot(item: PersonnelCompetenceAssessment) -> dict:
    return {
        "assessment_id": item.id,
        "user_id": item.user_id,
        "test_type": item.test_type,
        "method_code": item.method_code,
        "assessment_type": item.assessment_type,
        "outcome": item.outcome,
        "assessment_notes": item.assessment_notes,
        "evidence_reference": item.evidence_reference,
        "assessed_at": item.assessed_at.isoformat() if item.assessed_at else None,
        "review_due_at": item.review_due_at.isoformat() if item.review_due_at else None,
        "assessor_id": item.assessor_id,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


async def require_current_authorization(db: AsyncSession, *, user_id: int, test_type: str, method_code: str, at: datetime | None = None) -> PersonnelAuthorization:
    """Return a matching, currently effective authorization or raise 403."""
    person = await db.get(User, user_id, with_for_update=True)
    if person is None or not person.is_active:
        raise HTTPException(status_code=403, detail="Inactive or missing personnel cannot perform controlled laboratory work")
    now = at or datetime.now(timezone.utc)
    rows = await db.scalars(
        _current_authorizations_query(
            user_id=user_id, test_type=test_type, method_code=method_code, at=now
        )
    )
    for authorization in rows:
        latest_assessment = await db.scalar(
            _latest_competence_assessment_query(user_id=user_id, test_type=test_type, method_code=method_code)
        )
        if _authorization_and_assessment_are_current(
            authorization=authorization, assessment=latest_assessment, at=now,
        ):
            return authorization
    raise HTTPException(status_code=403, detail="No current authorization supported by a current competent assessment")



@router.post("", response_model=AuthorizationView, status_code=201)
async def create_authorization(
    payload: AuthorizationCreate,
    actor: Annotated[User, Depends(require_permission("personnel.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    target = await db.get(User, payload.user_id, with_for_update=True)
    if target is None:
        raise HTTPException(404, "User not found")
    if not target.is_active:
        raise HTTPException(409, "Cannot authorize an inactive user")
    if target.id == actor.id:
        raise HTTPException(403, "A person cannot issue their own method authorization")
    valid_from, valid_until = _normalized_authorization_period(payload.valid_from, payload.valid_until)
    overlapping = await db.scalar(_overlapping_active_authorization_query(
        user_id=payload.user_id, test_type=payload.test_type, method_code=payload.method_code,
        valid_from=valid_from, valid_until=valid_until,
    ))
    if overlapping is not None:
        raise HTTPException(409, "An active authorization already overlaps this person, test type, method and effective period")
    latest_assessment = await db.scalar(
        _latest_competence_assessment_query(
            user_id=payload.user_id, test_type=payload.test_type, method_code=payload.method_code
        )
    )
    now = datetime.now(timezone.utc)
    if latest_assessment is None or latest_assessment.outcome != "competent":
        raise HTTPException(409, "A current competent assessment is required before issuing this method authorization")
    assessed_at = latest_assessment.assessed_at
    if assessed_at.tzinfo is None:
        assessed_at = assessed_at.replace(tzinfo=timezone.utc)
    review_due = latest_assessment.review_due_at
    if review_due is not None and review_due.tzinfo is None:
        review_due = review_due.replace(tzinfo=timezone.utc)
    if assessed_at > now or assessed_at > valid_from or (review_due is not None and (review_due <= now or valid_from >= review_due)):
        raise HTTPException(409, "The latest competence assessment must be current and precede the authorization effective period")
    authorization_values = payload.model_dump()
    authorization_values["valid_from"] = valid_from
    authorization_values["valid_until"] = valid_until
    item = PersonnelAuthorization(**authorization_values, authorized_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="personnel.authorization.create",
                      entity_type="personnel_authorization", entity_id=str(item.id),
                      details=_personnel_authorization_audit_snapshot(item))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("", response_model=list[AuthorizationView])
async def list_authorizations(
    _: Annotated[User, Depends(require_permission("personnel.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: int | None = None,
):
    query = select(PersonnelAuthorization).order_by(PersonnelAuthorization.created_at.desc()).limit(500)
    if user_id is not None:
        query = query.where(PersonnelAuthorization.user_id == user_id)
    return list((await db.scalars(query)).all())



@router.get("/expiring", response_model=list[AuthorizationView])
async def list_authorizations_expiring(
    _: Annotated[User, Depends(require_permission("personnel.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    within_days: int = 30,
):
    """List active-person method authorizations already expired or expiring soon."""
    if within_days < 0 or within_days > 365:
        raise HTTPException(422, "within_days must be between 0 and 365")
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(days=within_days)
    return list((await db.scalars(_authorization_expiry_query(now=now, cutoff=cutoff))).all())



@router.post("/{authorization_id}/revoke", response_model=AuthorizationView)
async def revoke_authorization(
    authorization_id: int,
    actor: Annotated[User, Depends(require_permission("personnel.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(PersonnelAuthorization, authorization_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Authorization not found")
    if item.status != "active":
        raise HTTPException(409, "Only active authorizations can be revoked")
    item.status = "revoked"
    await write_audit(
        db, actor_user_id=actor.id, action="personnel.authorization.revoke",
        entity_type="personnel_authorization", entity_id=str(item.id),
        details={"revoked_authorization": _personnel_authorization_audit_snapshot(item)},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/competence-assessments", response_model=CompetenceAssessmentView, status_code=201)
async def create_competence_assessment(
    payload: CompetenceAssessmentCreate,
    actor: Annotated[User, Depends(require_permission("personnel.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    target = await db.get(User, payload.user_id, with_for_update=True)
    if target is None:
        raise HTTPException(404, "User not found")
    if not target.is_active:
        raise HTTPException(409, "Cannot assess an inactive user")
    if target.id == actor.id:
        raise HTTPException(403, "A person cannot assess their own competence")
    item = PersonnelCompetenceAssessment(**payload.model_dump(), assessor_id=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="personnel.competence_assessment.create",
        entity_type="personnel_competence_assessment", entity_id=str(item.id),
        details=_personnel_competence_audit_snapshot(item))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/competence-assessments/review-due", response_model=list[CompetenceAssessmentView])
async def list_competence_reviews_due(
    _: Annotated[User, Depends(require_permission("personnel.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    within_days: int = 30,
):
    """List latest active-person competence assessments due now or within the requested horizon."""
    if within_days < 0 or within_days > 365:
        raise HTTPException(422, "within_days must be between 0 and 365")
    cutoff = datetime.now(timezone.utc) + timedelta(days=within_days)
    return list((await db.scalars(_competence_review_due_query(at=cutoff))).all())


@router.get("/competence-assessments", response_model=list[CompetenceAssessmentView])
async def list_competence_assessments(
    _: Annotated[User, Depends(require_permission("personnel.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    user_id: int | None = None,
):
    query = select(PersonnelCompetenceAssessment).order_by(
        PersonnelCompetenceAssessment.assessed_at.desc(), PersonnelCompetenceAssessment.id.desc()
    ).limit(500)
    if user_id is not None:
        query = query.where(PersonnelCompetenceAssessment.user_id == user_id)
    return list((await db.scalars(query)).all())
