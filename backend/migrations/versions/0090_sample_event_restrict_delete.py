"""Preserve sample custody history when a sample is deleted.

SampleEvent is append-only evidence. A database-level cascading delete would
bypass the ORM guard, so sample deletion must be restricted while events exist.
"""
from alembic import op
import sqlalchemy as sa

revision = "0090_sample_event_restrict_delete"
down_revision = "0089_sample_workflow_uniqueness"
branch_labels = None
depends_on = None

FK_NAME = "fk_sample_events_sample_id_samples"
NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}


def _replace_sample_fk(*, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if "sample_events" not in inspector.get_table_names():
        raise RuntimeError("sample_events table is missing; cannot protect custody history")

    existing = [
        fk for fk in inspector.get_foreign_keys("sample_events")
        if fk.get("constrained_columns") == ["sample_id"]
        and fk.get("referred_table") == "samples"
    ]
    with op.batch_alter_table(
        "sample_events",
        recreate="always",
        naming_convention=NAMING_CONVENTION,
    ) as batch:
        for fk in existing:
            batch.drop_constraint(fk.get("name") or FK_NAME, type_="foreignkey")
        batch.create_foreign_key(
            FK_NAME, "samples", ["sample_id"], ["id"], ondelete=ondelete
        )


def upgrade() -> None:
    _replace_sample_fk(ondelete="RESTRICT")


def downgrade() -> None:
    # Restore the historical cascade behavior only when explicitly downgrading.
    _replace_sample_fk(ondelete="CASCADE")
