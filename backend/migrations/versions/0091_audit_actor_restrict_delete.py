"""Preserve audit actor attribution when a user is deleted."""
from alembic import op
import sqlalchemy as sa

revision = "0091_audit_actor_restrict_delete"
down_revision = "0090_sample_event_restrict_delete"
branch_labels = None
depends_on = None

FK_NAME = "fk_audit_logs_actor_user_id_users"


def _replace_actor_fk(*, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if "audit_logs" not in inspector.get_table_names():
        raise RuntimeError("audit_logs table is missing; cannot protect audit attribution")
    existing = [
        fk for fk in inspector.get_foreign_keys("audit_logs")
        if fk.get("constrained_columns") == ["actor_user_id"]
        and fk.get("referred_table") == "users"
    ]
    if len(existing) == 1 and (existing[0].get("options") or {}).get("ondelete", "").upper() == ondelete:
        return
    for fk in existing:
        if not fk.get("name"):
            raise RuntimeError("audit_logs.actor_user_id foreign key has no discoverable name")
        op.drop_constraint(fk["name"], "audit_logs", type_="foreignkey")
    op.create_foreign_key(FK_NAME, "audit_logs", "users", ["actor_user_id"], ["id"], ondelete=ondelete)


def upgrade() -> None:
    _replace_actor_fk(ondelete="RESTRICT")


def downgrade() -> None:
    _replace_actor_fk(ondelete="SET NULL")
