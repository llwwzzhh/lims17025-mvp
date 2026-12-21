"""Preserve complaint workflow events as permanent audit evidence."""
from alembic import op
import sqlalchemy as sa

revision = "0104_complaint_event_restrict_delete"
down_revision = "0103_legacy_delivery_pdf_artifacts"
branch_labels = None
depends_on = None


def _replace_complaint_event_fk(*, ondelete: str) -> None:
    table = "laboratory_complaint_events"
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        raise RuntimeError("laboratory_complaint_events table is missing; cannot protect complaint history")
    existing = [
        fk for fk in inspector.get_foreign_keys(table)
        if fk.get("constrained_columns") == ["complaint_id"]
        and fk.get("referred_table") == "laboratory_complaints"
    ]
    if len(existing) == 1 and (existing[0].get("options") or {}).get("ondelete", "").upper() == ondelete:
        return
    for fk in existing:
        if not fk.get("name"):
            raise RuntimeError("complaint event foreign key has no discoverable name")
        op.drop_constraint(fk["name"], table, type_="foreignkey")
    op.create_foreign_key(
        None, table, "laboratory_complaints", ["complaint_id"], ["id"], ondelete=ondelete
    )


def upgrade() -> None:
    _replace_complaint_event_fk(ondelete="RESTRICT")


def downgrade() -> None:
    _replace_complaint_event_fk(ondelete="CASCADE")
