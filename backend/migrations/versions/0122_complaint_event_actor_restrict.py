"""Retain user attribution for immutable complaint event history."""
from alembic import op
import sqlalchemy as sa

revision = "0122_complaint_event_actor_restrict"
down_revision = "0121_unique_reliability_replacement_delivery_notice"
branch_labels = None
depends_on = None


def _replace_actor_fk(*, ondelete: str) -> None:
    table = "laboratory_complaint_events"
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        raise RuntimeError("laboratory_complaint_events table is missing")
    existing = [
        fk for fk in inspector.get_foreign_keys(table)
        if fk.get("constrained_columns") == ["actor_user_id"]
        and fk.get("referred_table") == "users"
    ]
    if len(existing) == 1 and (existing[0].get("options") or {}).get("ondelete", "").upper() == ondelete:
        return
    with op.batch_alter_table(table) as batch_op:
        for fk in existing:
            if not fk.get("name"):
                raise RuntimeError("complaint event actor foreign key has no discoverable name")
            batch_op.drop_constraint(fk["name"], type_="foreignkey")
        batch_op.create_foreign_key(
            "fk_lab_complaint_events_actor_user_id_users",
            "users", ["actor_user_id"], ["id"], ondelete=ondelete
        )


def upgrade() -> None:
    _replace_actor_fk(ondelete="RESTRICT")


def downgrade() -> None:
    _replace_actor_fk(ondelete="NO ACTION")
