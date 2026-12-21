"""Create the initial administrator account interactively after Alembic migrations."""

import asyncio
import getpass
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.security import hash_password
from app.db import SessionLocal, engine
from app.models.identity import Role, User


def require_current_migration_revision(current_revision: str | None, expected_revision: str) -> None:
    if current_revision != expected_revision:
        raise RuntimeError(
            "Database schema is not at the current Alembic head. "
            "Run 'alembic upgrade head' before creating the administrator."
        )


def validate_initial_admin_password(password: str, username: str) -> None:
    if len(password) < 12:
        raise ValueError("Password must be at least 12 characters")
    if username and username.casefold() in password.casefold():
        raise ValueError("Password must not contain the administrator username")
    character_classes = sum(
        (
            any(character.islower() for character in password),
            any(character.isupper() for character in password),
            any(character.isdigit() for character in password),
            any(not character.isalnum() for character in password),
        )
    )
    if character_classes < 3:
        raise ValueError("Password must include at least three of: lowercase, uppercase, number and symbol")


async def main() -> None:
    config_path = Path(__file__).resolve().parents[1] / "alembic.ini"
    expected_revision = ScriptDirectory.from_config(Config(str(config_path))).get_current_head()
    if expected_revision is None:
        raise SystemExit("Alembic has no current migration head.")

    try:
        async with engine.connect() as connection:
            current_revision = await connection.scalar(text("SELECT version_num FROM alembic_version"))
    except SQLAlchemyError as exc:
        raise SystemExit(
            "Database migrations are not applied. Run 'alembic upgrade head' before creating the administrator."
        ) from exc

    try:
        require_current_migration_revision(current_revision, expected_revision)
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc

    async with SessionLocal() as session:
        existing_admin = await session.scalar(
            select(User.username).join(User.roles).where(Role.key == "admin").limit(1)
        )
        if existing_admin is not None:
            raise SystemExit(
                "An administrator already exists. Create additional accounts through the authenticated user-management API."
            )

        username = input("Admin username: ").strip()
        full_name = input("Admin full name: ").strip()
        password = getpass.getpass("Admin password (12+ characters): ")
        if not username or not full_name:
            raise SystemExit("Admin username and full name are required")
        try:
            validate_initial_admin_password(password, username)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        if await session.scalar(select(User).where(User.username == username)):
            raise SystemExit("Username already exists")
        role = await session.scalar(select(Role).where(Role.key == "admin"))
        if role is None:
            role = Role(key="admin", name="系统管理员", permissions=["*"])
            session.add(role)
            await session.flush()
        session.add(User(username=username, full_name=full_name, password_hash=hash_password(password), roles=[role]))
        await session.commit()
    await engine.dispose()
    print("Administrator created. Store credentials securely.")


if __name__ == "__main__":
    asyncio.run(main())
