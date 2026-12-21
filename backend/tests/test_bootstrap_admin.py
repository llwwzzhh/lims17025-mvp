"""Bootstrap administrator creation must never bypass Alembic migrations."""

import ast
from pathlib import Path

import pytest

from app.bootstrap_admin import require_current_migration_revision


def test_bootstrap_admin_accepts_only_the_current_migration_head():
    require_current_migration_revision("0240_current_head", "0240_current_head")


@pytest.mark.parametrize("current_revision", [None, "", "0001_initial_schema", "stale_revision"])
def test_bootstrap_admin_rejects_missing_or_stale_migration_revision(current_revision):
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        require_current_migration_revision(current_revision, "0240_current_head")


def test_bootstrap_admin_does_not_create_or_mutate_schema():
    source_path = Path(__file__).resolve().parents[1] / "app" / "bootstrap_admin.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    schema_creation_calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"create_all", "create_table"}
    ]
    assert schema_creation_calls == []


def test_bootstrap_creates_first_admin_and_refuses_second(monkeypatch):
    import asyncio
    import os
    import uuid

    if os.getenv("LIMS_RUN_E2E") != "1":
        pytest.skip("requires a migrated disposable PostgreSQL database")

    from sqlalchemy import select
    from app import bootstrap_admin
    from app.core.security import verify_password
    from app.db import SessionLocal, engine
    from app.models.identity import Role, User

    username = "bootstrap_" + uuid.uuid4().hex[:12]
    password = "Trial-Admin-Password-2026!"
    answers = iter([username, "试用环境首位管理员"])
    monkeypatch.setattr("builtins.input", lambda _prompt: next(answers))
    monkeypatch.setattr(bootstrap_admin.getpass, "getpass", lambda _prompt: password)

    async def exercise_bootstrap():
        try:
            await bootstrap_admin.main()
            async with SessionLocal() as session:
                user = await session.scalar(select(User).where(User.username == username))
                assert user is not None
                assert user.full_name == "试用环境首位管理员"
                assert user.is_active is True
                assert verify_password(password, user.password_hash)
                assert {role.key for role in user.roles} == {"admin"}
                assert await session.scalar(select(Role.id).where(Role.key == "admin")) is not None

            with pytest.raises(SystemExit, match="An administrator already exists"):
                await bootstrap_admin.main()
        finally:
            # The following TestClient E2E test uses a different event loop.
            # Always clear asyncpg connections, including when the second run is refused.
            await engine.dispose()

    asyncio.run(exercise_bootstrap())


@pytest.mark.parametrize(
    "password,username",
    [
        ("short1!", "administrator"),
        ("abcdefghijkl", "administrator"),
        ("ABCDEFGHIJKL1!", "administrator"),
        ("Administrator-2026!", "Administrator"),
    ],
)
def test_initial_admin_password_rejects_weak_or_username_bound_values(password, username):
    from app.bootstrap_admin import validate_initial_admin_password

    with pytest.raises(ValueError):
        validate_initial_admin_password(password, username)


def test_initial_admin_password_accepts_long_mixed_password():
    from app.bootstrap_admin import validate_initial_admin_password

    validate_initial_admin_password("Trial-Admin-Password-2026!", "first.admin")

