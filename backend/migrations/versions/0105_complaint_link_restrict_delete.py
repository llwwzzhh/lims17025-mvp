
"""Preserve complaint-to-nonconformity linkage history."""
from alembic import op
import sqlalchemy as sa

revision = "0105_complaint_link_restrict_delete"
down_revision = "0104_complaint_event_restrict_delete"
branch_labels = None
depends_on = None

FK_NAME = "fk_laboratory_complaint_nonconformities_complaint_id_laboratory_complaints"
NAMING_CONVENTION = {"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}


def _replace_complaint_link_fk(*, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if "laboratory_complaint_nonconformities" not in inspector.get_table_names():
        raise RuntimeError("laboratory_complaint_nonconformities table is missing")
    existing = [
        fk for fk in inspector.get_foreign_keys("laboratory_complaint_nonconformities")
        if fk.get("constrained_columns") == ["complaint_id"]
        and fk.get("referred_table") == "laboratory_complaints"
    ]
    with op.batch_alter_table(
        "laboratory_complaint_nonconformities",
        recreate="always",
        naming_convention=NAMING_CONVENTION,
    ) as batch:
        for fk in existing:
            batch.drop_constraint(fk.get("name") or FK_NAME, type_="foreignkey")
        batch.create_foreign_key(
            FK_NAME, "laboratory_complaints", ["complaint_id"], ["id"], ondelete=ondelete
        )


def upgrade() -> None:
    _replace_complaint_link_fk(ondelete="RESTRICT")


def downgrade() -> None:
    _replace_complaint_link_fk(ondelete="CASCADE")
