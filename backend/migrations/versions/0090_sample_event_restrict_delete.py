"""Preserve sample custody history when a sample is deleted."""
from alembic import op
import sqlalchemy as sa

revision = "0090_sample_event_restrict_delete"
down_revision = "0089_sample_workflow_uniqueness"
branch_labels = None
depends_on = None

FK_NAME = "fk_sample_events_sample_id_samples"


def _replace_sample_fk(*, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if "sample_events" not in inspector.get_table_names():
        raise RuntimeError("sample_events table is missing; cannot protect custody history")
    existing = [
        fk for fk in inspector.get_foreign_keys("sample_events")
        if fk.get("constrained_columns") == ["sample_id"]
        and fk.get("referred_table") == "samples"
    ]
    if len(existing) == 1 and (existing[0].get("options") or {}).get("ondelete", "").upper() == ondelete:
        return
    for fk in existing:
        if not fk.get("name"):
            raise RuntimeError("sample_events.sample_id foreign key has no discoverable name")
        op.drop_constraint(fk["name"], "sample_events", type_="foreignkey")
    op.create_foreign_key(FK_NAME, "sample_events", "samples", ["sample_id"], ["id"], ondelete=ondelete)


def upgrade() -> None:
    _replace_sample_fk(ondelete="RESTRICT")


def downgrade() -> None:
    _replace_sample_fk(ondelete="CASCADE")
