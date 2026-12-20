"""Personnel competence and authorization endpoints."""
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import AuditLog, User
from app.models.personnel import PersonnelAuthorization, PersonnelCompetenceAssessment
from app.schemas_personnel import AuthorizationCreate, AuthorizationView, CompetenceAssessmentCreate, CompetenceAssessmentView

router = APIRouter(prefix="/api/personnel-authorizations", tags=["personnel competence"])

async def _load_complete_personnel_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read all matching personnel register rows in bounded batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)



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


def _qualification_change_impact(
    *, authorization: PersonnelAuthorization, record_audits: list[AuditLog],
    revocation_audits: list[AuditLog], competence_audits: list[AuditLog],
) -> dict:
    """Identify immutable measurements captured after relevant qualification changes."""
    def as_datetime(value):
        if not value:
            return None
        try:
            parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
            return _as_utc(parsed)
        except (TypeError, ValueError):
            return None

    revoke_events = sorted(
        (entry for entry in revocation_audits
         if entry.entity_type == "personnel_authorization"
         and entry.entity_id == str(authorization.id)
         and entry.action == "personnel.authorization.revoke"),
        key=lambda entry: (_as_utc(entry.created_at), entry.id or 0),
    )
    revoked_at = _as_utc(revoke_events[-1].created_at) if revoke_events else None
    competence_changes = []
    for entry in competence_audits:
        details = entry.details or {}
        if (
            entry.action == "personnel.competence_assessment.create"
            and details.get("user_id") == authorization.user_id
            and details.get("test_type") == authorization.test_type
            and details.get("method_code") == authorization.method_code
            and details.get("outcome") != "competent"
        ):
            effective_at = as_datetime(details.get("assessed_at")) or _as_utc(entry.created_at)
            competence_changes.append((effective_at, details.get("assessment_id"), details.get("outcome")))
    impacts = []
    malformed = []
    for entry in record_audits:
        details = entry.details or {}
        snapshot = details.get("personnel_qualification_snapshot")
        if not isinstance(snapshot, dict) or snapshot.get("user_id") != authorization.user_id:
            continue
        scopes = snapshot.get("scopes")
        if not isinstance(scopes, list):
            malformed.append(entry.entity_id)
            continue
        matching = next((scope for scope in scopes
                         if isinstance(scope, dict)
                         and scope.get("test_type") == authorization.test_type
                         and isinstance(scope.get("authorization"), dict)
                         and scope["authorization"].get("id") == authorization.id), None)
        if matching is None:
            continue
        captured_at = as_datetime(snapshot.get("captured_at"))
        if captured_at is None:
            malformed.append(entry.entity_id)
            continue
        reasons = []
        if revoked_at is not None and captured_at >= revoked_at:
            reasons.append({"code": "measurement_after_authorization_revocation",
                            "changed_at": revoked_at.isoformat()})
        auth_valid_until = as_datetime(matching["authorization"].get("valid_until"))
        if auth_valid_until is not None and captured_at >= auth_valid_until:
            reasons.append({"code": "measurement_after_authorization_expiry",
                            "changed_at": auth_valid_until.isoformat()})
        assessment = matching.get("competence_assessment")
        review_due = as_datetime(assessment.get("review_due_at")) if isinstance(assessment, dict) else None
        if review_due is not None and captured_at >= review_due:
            reasons.append({"code": "measurement_after_competence_review_due",
                            "changed_at": review_due.isoformat()})
        for changed_at, assessment_id, outcome in competence_changes:
            if captured_at >= changed_at:
                reasons.append({"code": "measurement_after_noncompetent_assessment",
                                "assessment_id": assessment_id, "outcome": outcome,
                                "changed_at": changed_at.isoformat()})
        if reasons:
            impacts.append({
                "test_record_id": int(entry.entity_id),
                "sample_code": details.get("sample_code"),
                "parameter_code": details.get("parameter_code"),
                "measured_at": details.get("measured_at"),
                "qualification_captured_at": captured_at.isoformat(),
                "reasons": reasons,
            })
    warnings = []
    if authorization.status == "revoked" and revoked_at is None:
        warnings.append({"code": "authorization_revocation_audit_missing",
                         "authorization_id": authorization.id})
    warnings.extend({"code": "malformed_measurement_qualification_snapshot",
                     "test_record_id": record_id} for record_id in malformed)
    return {
        "authorization_id": authorization.id,
        "user_id": authorization.user_id,
        "test_type": authorization.test_type,
        "method_code": authorization.method_code,
        "authorization_status": authorization.status,
        "impacted_measurements": impacts,
        "impact_count": len(impacts),
        "integrity_warnings": warnings,
        "integrity_status": "attention_required" if warnings else "consistent",
        "read_only": True,
        "requires_human_impact_disposition": bool(impacts),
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
    query = select(PersonnelAuthorization).order_by(PersonnelAuthorization.created_at.desc(), PersonnelAuthorization.id.desc())
    if user_id is not None:
        query = query.where(PersonnelAuthorization.user_id == user_id)
    return await _load_complete_personnel_rows(db, query)



@router.get("/expiring/paged")
async def list_authorizations_expiring_paged(
    _: Annotated[User, Depends(require_permission("personnel.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    within_days: int = 30,
    limit: int = 100,
    offset: int = 0,
):
    """Return a complete, pageable personnel authorization expiry worklist."""
    if within_days < 0 or within_days > 365:
        raise HTTPException(422, "within_days must be between 0 and 365")
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(days=within_days)
    base_query = _authorization_expiry_query(now=now, cutoff=cutoff)
    page_query = base_query.limit(limit).offset(offset)
    count_query = select(func.count()).select_from(base_query.order_by(None).limit(None).subquery())
    items = list((await db.scalars(page_query)).all())
    total = int(await db.scalar(count_query) or 0)
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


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



@router.get("/{authorization_id}/qualification-impact")
async def get_authorization_qualification_impact(
    authorization_id: int,
    _: Annotated[User, Depends(require_permission("personnel.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Read-only impact review for measurements following personnel qualification changes."""
    authorization = await db.get(PersonnelAuthorization, authorization_id)
    if authorization is None:
        raise HTTPException(404, "Authorization not found")
    revocation_audits = list((await db.scalars(
        select(AuditLog).where(
            AuditLog.entity_type == "personnel_authorization",
            AuditLog.entity_id == str(authorization.id),
            AuditLog.action == "personnel.authorization.revoke",
        ).order_by(AuditLog.created_at, AuditLog.id)
    )).all())
    record_audits = list((await db.scalars(
        select(AuditLog).where(
            AuditLog.entity_type == "laboratory_optocoupler_test_record",
            AuditLog.action == "laboratory.optocoupler_test.record",
            AuditLog.actor_user_id == authorization.user_id,
        ).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(5000)
    )).all())
    competence_audits = list((await db.scalars(
        select(AuditLog).where(
            AuditLog.entity_type == "personnel_competence_assessment",
            AuditLog.action == "personnel.competence_assessment.create",
        ).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(5000)
    )).all())
    result = _qualification_change_impact(
        authorization=authorization, record_audits=record_audits,
        revocation_audits=revocation_audits, competence_audits=competence_audits,
    )
    result["review_window_limited"] = len(record_audits) == 5000 or len(competence_audits) == 5000
    return result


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
    # Persist creation time from PostgreSQL so its immutable guard cannot see app/DB clock skew.\n    created_at = await db.scalar(select(func.now()))\n    item = PersonnelCompetenceAssessment(**payload.model_dump(), assessor_id=actor.id, created_at=created_at)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="personnel.competence_assessment.create",
        entity_type="personnel_competence_assessment", entity_id=str(item.id),
        details=_personnel_competence_audit_snapshot(item))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/competence-assessments/review-due/paged")
async def list_competence_reviews_due_paged(
    _: Annotated[User, Depends(require_permission("personnel.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    within_days: int = 30,
    limit: int = 100,
    offset: int = 0,
):
    """Return a complete, pageable latest-assessment review-due worklist."""
    if within_days < 0 or within_days > 365:
        raise HTTPException(422, "within_days must be between 0 and 365")
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    cutoff = datetime.now(timezone.utc) + timedelta(days=within_days)
    base_query = _competence_review_due_query(at=cutoff)
    page_query = base_query.limit(limit).offset(offset)
    count_query = select(func.count()).select_from(base_query.order_by(None).limit(None).subquery())
    items = list((await db.scalars(page_query)).all())
    total = int(await db.scalar(count_query) or 0)
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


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
    )
    if user_id is not None:
        query = query.where(PersonnelCompetenceAssessment.user_id == user_id)
    return await _load_complete_personnel_rows(db, query)
