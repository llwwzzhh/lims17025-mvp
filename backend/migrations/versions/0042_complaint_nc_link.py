"""Link independent laboratory complaints to nonconformity records."""
from alembic import op
import sqlalchemy as sa

revision = "0042_complaint_nc_link"
down_revision = "0041_nc_risk_level"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_complaint_nonconformities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("complaint_id", sa.Integer(), sa.ForeignKey("laboratory_complaints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("nonconformity_id", sa.Integer(), sa.ForeignKey("nonconformities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("linkage_reason", sa.Text(), nullable=False),
        sa.Column("linked_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("complaint_id", "nonconformity_id", name="uq_lab_complaint_nonconformity"),
    )
    op.create_index("ix_laboratory_complaint_nonconformities_complaint_id", "laboratory_complaint_nonconformities", ["complaint_id"])
    op.create_index("ix_laboratory_complaint_nonconformities_nonconformity_id", "laboratory_complaint_nonconformities", ["nonconformity_id"])
    op.create_index("ix_laboratory_complaint_nonconformities_linked_at", "laboratory_complaint_nonconformities", ["linked_at"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_complaint_nonconformities_linked_at", table_name="laboratory_complaint_nonconformities")
    op.drop_index("ix_laboratory_complaint_nonconformities_nonconformity_id", table_name="laboratory_complaint_nonconformities")
    op.drop_index("ix_laboratory_complaint_nonconformities_complaint_id", table_name="laboratory_complaint_nonconformities")
    op.drop_table("laboratory_complaint_nonconformities")
