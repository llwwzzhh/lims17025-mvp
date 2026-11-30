"""Personnel competence and authorization endpoints."""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.personnel import PersonnelAuthorization
from app.schemas_personnel import AuthorizationCreate, AuthorizationView

router = APIRouter(prefix="/api/personnel-authorizations", tags=["personnel competence"])

async def require_current_authorization(db: AsyncSession, *, user_id: int, test_type: str, method_code: str, at: datetime | None = None) -> PersonnelAuthorization:
    """Return a matching, currently effective authorization or raise 403."""
    now = at or datetime.now(timezone.utc)
    rows = await db.scalars(
        select(PersonnelAuthorization).where(
            PersonnelAuthorization.user_id == user_id,
            PersonnelAuthorization.test_type == test_type,
            PersonnelAuthorization.method_code == method_code,
            PersonnelAuthorization.status == "active",
            PersonnelAuthorization.valid_from <= now,
        ).order_by(PersonnelAuthorization.valid_from.desc())
    )
    for authorization in rows:
        valid_until = authorization.valid_until
        if valid_until is not None:
            if valid_until.tzinfo is None:
                valid_until = valid_until.replace(tzinfo=timezone.utc)
            if valid_until < now:
                continue
        return authorization
    raise HTTPException(status_code=403, detail="No current personnel authorization for this test type and method")



@router.post("", response_model=AuthorizationView, status_code=201)
async def create_authorization(
    payload: AuthorizationCreate,
    actor: Annotated[User, Depends(require_permission("personnel.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    target = await db.get(User, payload.user_id)
    if target is None:
        raise HTTPException(404, "User not found")
    if not target.is_active:
        raise HTTPException(409, "Cannot authorize an inactive user")
    item = PersonnelAuthorization(**payload.model_dump(), authorized_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="personnel.authorization.create",
                      entity_type="personnel_authorization", entity_id=str(item.id),
                      details={"user_id": item.user_id, "test_type": item.test_type, "method_code": item.method_code})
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


@router.post("/{authorization_id}/revoke", response_model=AuthorizationView)
async def revoke_authorization(
    authorization_id: int,
    actor: Annotated[User, Depends(require_permission("personnel.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(PersonnelAuthorization, authorization_id)
    if item is None:
        raise HTTPException(404, "Authorization not found")
    if item.status != "active":
        raise HTTPException(409, "Only active authorizations can be revoked")
    item.status = "revoked"
    await write_audit(db, actor_user_id=actor.id, action="personnel.authorization.revoke",
                      entity_type="personnel_authorization", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item
