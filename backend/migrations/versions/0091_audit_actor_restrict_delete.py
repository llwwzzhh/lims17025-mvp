"""Preserve audit actor attribution when a user is deleted.

AuditLog is append-only. SET NULL would silently rewrite historical actor
attribution outside the ORM guard, so deletion must be restricted instead.
"""
from alembic import op
import sqlalchemy as sa

revision = "0091_audit_actor_restrict_delete"
down_revision = "0090_sample_event_restrict_delete"
branch_labels = None
depends_on = None

FK_NAME = "fk_audit_logs_actor_user_id_users"
NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}


def _replace_actor_fk(*, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if "audit_logs" not in inspector.get_table_names():
        raise RuntimeError("audit_logs table is missing; cannot protect audit attribution")

    existing = [
        fk for fk in inspector.get_foreign_keys("audit_logs")
        if fk.get("constrained_columns") == ["actor_user_id"]
        and fk.get("referred_table") == "users"
    ]
    with op.batch_alter_table(
        "audit_logs",
        recreate="always",
        naming_convention=NAMING_CONVENTION,
    ) as batch:
        for fk in existing:
            batch.drop_constraint(fk.get("name") or FK_NAME, type_="foreignkey")
        batch.create_foreign_key(
            FK_NAME, "users", ["actor_user_id"], ["id"], ondelete=ondelete
        )


def upgrade() -> None:
    _replace_actor_fk(ondelete="RESTRICT")


def downgrade() -> None:
    _replace_actor_fk(ondelete="SET NULL")
