"""Preserve immutable reliability event history and actor attribution."""
from alembic import op
import sqlalchemy as sa

revision = "0123_reliability_event_history_restrict"
down_revision = "0122_complaint_event_actor_restrict"
branch_labels = None
depends_on = None


def _replace_event_foreign_keys(*, ondelete: str) -> None:
    table = "laboratory_reliability_events"
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        raise RuntimeError("laboratory_reliability_events table is missing")

    specifications = (
        ("study_id", "laboratory_reliability_studies", "id",
         "fk_lab_reliability_events_study_id_studies"),
        ("actor_user_id", "users", "id",
         "fk_lab_reliability_events_actor_user_id_users"),
    )
    existing_by_column = {}
    for foreign_key in inspector.get_foreign_keys(table):
        columns = foreign_key.get("constrained_columns") or []
        if len(columns) == 1 and columns[0] in {item[0] for item in specifications}:
            existing_by_column[columns[0]] = foreign_key

    changes = []
    for column, referred_table, referred_column, constraint_name in specifications:
        existing = existing_by_column.get(column)
        current_ondelete = ((existing.get("options") or {}).get("ondelete") or "NO ACTION").upper() if existing else None
        if existing and current_ondelete == ondelete:
            continue
        if existing and not existing.get("name"):
            raise RuntimeError(f"reliability event {column} foreign key has no discoverable name")
        changes.append((column, referred_table, referred_column, constraint_name, existing))

    if not changes:
        return

    with op.batch_alter_table(table) as batch_op:
        for column, _, _, _, existing in changes:
            if existing:
                batch_op.drop_constraint(existing["name"], type_="foreignkey")
        for column, referred_table, referred_column, constraint_name, _ in changes:
            batch_op.create_foreign_key(
                constraint_name, referred_table, [column], [referred_column],
                ondelete=ondelete,
            )


def upgrade() -> None:
    _replace_event_foreign_keys(ondelete="RESTRICT")


def downgrade() -> None:
    _replace_event_foreign_keys(ondelete="NO ACTION")
