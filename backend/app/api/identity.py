"""Authentication and user administration API."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, current_user, hash_password, require_permission, verify_password
from app.db import get_db
from app.models.identity import AuditLog, Role, User
from app.schemas import LoginRequest, TokenView, UserCreate, UserView, UserUpdate, RoleView

router = APIRouter(prefix="/api", tags=["identity"])


def user_view(user: User) -> UserView:
    permissions = sorted({permission for role in user.roles for permission in (role.permissions or [])})
    return UserView(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        is_active=user.is_active,
        roles=[role.key for role in user.roles],
        permissions=permissions,
    )


def _validate_user_admin_change(*, target_user_id: int, actor_user_id: int, current_is_active: bool, next_is_active: bool | None, current_is_admin: bool, next_is_admin: bool, active_admin_count: int) -> None:
    if target_user_id == actor_user_id and next_is_active is False:
        raise HTTPException(409, "Administrators cannot deactivate their own account")
    if current_is_admin and not next_is_admin and current_is_active and active_admin_count <= 1:
        raise HTTPException(409, "The last active administrator cannot be demoted")
    if current_is_admin and next_is_active is False and active_admin_count <= 1:
        raise HTTPException(409, "The last active administrator cannot be deactivated")


@router.post("/auth/token", response_model=TokenView)
async def login(payload: LoginRequest, db: Annotated[AsyncSession, Depends(get_db)]) -> TokenView:
    user = await db.scalar(select(User).where(User.username == payload.username))
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect username or password")
    db.add(AuditLog(actor_user_id=user.id, action="auth.login", entity_type="user", entity_id=str(user.id), details={}))
    await db.commit()
    return TokenView(access_token=create_access_token(user.id))


@router.get("/auth/me", response_model=UserView)
async def me(user: Annotated[User, Depends(current_user)]) -> UserView:
    return user_view(user)


@router.post("/users", response_model=UserView, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreate,
    actor: Annotated[User, Depends(require_permission("users.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserView:
    existing = await db.scalar(select(User).where(User.username == payload.username))
    if existing:
        raise HTTPException(status_code=409, detail="Username already exists")
    roles = list((await db.scalars(select(Role).where(Role.key.in_(payload.role_keys)))).all()) if payload.role_keys else []
    if len(roles) != len(set(payload.role_keys)):
        raise HTTPException(status_code=422, detail="One or more role keys are unknown")
    user = User(username=payload.username, full_name=payload.full_name, password_hash=hash_password(payload.password), roles=roles)
    db.add(user)
    await db.flush()
    db.add(AuditLog(actor_user_id=actor.id, action="user.create", entity_type="user", entity_id=str(user.id), details={"username": user.username, "roles": payload.role_keys}))
    await db.commit()
    await db.refresh(user)
    return user_view(user)


@router.get("/users", response_model=list[UserView])
async def list_users(
    _: Annotated[User, Depends(require_permission("users.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[UserView]:
    users = await db.scalars(select(User).order_by(User.id))
    return [user_view(user) for user in users]


@router.get("/roles", response_model=list[RoleView])
async def list_roles(
    _: Annotated[User, Depends(require_permission("users.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> list[RoleView]:
    roles = await db.scalars(select(Role).order_by(Role.key))
    return [RoleView(id=role.id, key=role.key, name=role.name, permissions=role.permissions or []) for role in roles]


@router.patch("/users/{user_id}", response_model=UserView)
async def update_user(
    user_id: int,
    payload: UserUpdate,
    actor: Annotated[User, Depends(require_permission("users.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UserView:
    if not payload.model_fields_set:
        raise HTTPException(422, "At least one user field must be supplied")
    admin_role = await db.scalar(select(Role).where(Role.key == "admin").with_for_update())
    if admin_role is None:
        raise HTTPException(409, "The administrator role is not configured")
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(404, "User not found")
    old_full_name = user.full_name
    old_is_active = user.is_active
    old_roles = {role.key for role in user.roles}
    new_roles = old_roles
    if payload.role_keys is not None:
        if len(payload.role_keys) != len(set(payload.role_keys)):
            raise HTTPException(422, "Duplicate role keys are not allowed")
        roles = list((await db.scalars(select(Role).where(Role.key.in_(payload.role_keys)))).all()) if payload.role_keys else []
        if len(roles) != len(payload.role_keys):
            raise HTTPException(422, "One or more role keys are unknown")
        new_roles = {role.key for role in roles}
    is_admin_before = "admin" in old_roles
    is_admin_after = "admin" in new_roles
    active_admin_count = await db.scalar(
        select(func.count(func.distinct(User.id))).join(User.roles).where(User.is_active.is_(True), Role.key == "admin")
    ) or 0
    _validate_user_admin_change(
        target_user_id=user.id, actor_user_id=actor.id,
        current_is_active=user.is_active,
        next_is_active=payload.is_active,
        current_is_admin=is_admin_before,
        next_is_admin=is_admin_after,
        active_admin_count=active_admin_count,
    )
    if payload.full_name is not None:
        if not payload.full_name.strip():
            raise HTTPException(422, "Full name cannot be blank")
        user.full_name = payload.full_name.strip()
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.role_keys is not None:
        user.roles = roles
    await db.flush()
    db.add(AuditLog(
        actor_user_id=actor.id, action="user.update", entity_type="user", entity_id=str(user.id),
        details={"full_name": {"before": old_full_name, "after": user.full_name} if payload.full_name is not None else None,
            "is_active": {"before": old_is_active, "after": user.is_active} if payload.is_active is not None else None,
            "roles": {"before": sorted(old_roles), "after": sorted(new_roles)} if payload.role_keys is not None else None},
    ))
    await db.commit()
    await db.refresh(user)
    return user_view(user)
