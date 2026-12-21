"""Retain actor attribution for semiconductor failure-analysis history."""
from alembic import op
import sqlalchemy as sa

revision = "0124_fa_history_actor_restrict"
down_revision = "0123_reliability_event_history_restrict"
branch_labels = None
depends_on = None


def _replace_actor_foreign_key(*, table: str, column: str, constraint_name: str, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        raise RuntimeError(f"{table} table is missing")

    existing = None
    for foreign_key in inspector.get_foreign_keys(table):
        columns = foreign_key.get("constrained_columns") or []
        if columns == [column]:
            existing = foreign_key
            break

    current_ondelete = (
        ((existing.get("options") or {}).get("ondelete") or "NO ACTION").upper()
        if existing else None
    )
    if existing and current_ondelete == ondelete:
        return
    if existing and not existing.get("name"):
        raise RuntimeError(f"{table}.{column} foreign key has no discoverable name")

    with op.batch_alter_table(table) as batch_op:
        if existing:
            batch_op.drop_constraint(existing["name"], type_="foreignkey")
        batch_op.create_foreign_key(
            constraint_name, "users", [column], ["id"], ondelete=ondelete,
        )


def upgrade() -> None:
    _replace_actor_foreign_key(
        table="ic_failure_analysis_events", column="actor_user_id",
        constraint_name="fk_ic_fa_events_actor_user_id_users", ondelete="RESTRICT",
    )
    _replace_actor_foreign_key(
        table="ic_failure_analysis_evidence", column="linked_by",
        constraint_name="fk_ic_fa_evidence_linked_by_users", ondelete="RESTRICT",
    )
    _replace_actor_foreign_key(
        table="ic_failure_analysis_attachments", column="uploaded_by",
        constraint_name="fk_ic_fa_attachments_uploaded_by_users", ondelete="RESTRICT",
    )


def downgrade() -> None:
    _replace_actor_foreign_key(
        table="ic_failure_analysis_attachments", column="uploaded_by",
        constraint_name="fk_ic_fa_attachments_uploaded_by_users", ondelete="NO ACTION",
    )
    _replace_actor_foreign_key(
        table="ic_failure_analysis_evidence", column="linked_by",
        constraint_name="fk_ic_fa_evidence_linked_by_users", ondelete="NO ACTION",
    )
    _replace_actor_foreign_key(
        table="ic_failure_analysis_events", column="actor_user_id",
        constraint_name="fk_ic_fa_events_actor_user_id_users", ondelete="NO ACTION",
    )
