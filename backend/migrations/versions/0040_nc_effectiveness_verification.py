"""Add independently verified NC effectiveness and due-date tracking."""
from alembic import op
import sqlalchemy as sa

revision = "0040_nc_effectiveness_verification"
down_revision = "0039_opto_report_notice"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("nonconformities", sa.Column("due_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("nonconformities", sa.Column("effectiveness_verified_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True))
    op.add_column("nonconformities", sa.Column("effectiveness_verified_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("nonconformities", sa.Column("effectiveness_outcome", sa.String(length=20), nullable=True))
    op.add_column("nonconformities", sa.Column("effectiveness_evidence_reference", sa.String(length=1000), nullable=True))
    op.create_index("ix_nonconformities_due_at", "nonconformities", ["due_at"])


def downgrade() -> None:
    op.drop_index("ix_nonconformities_due_at", table_name="nonconformities")
    op.drop_column("nonconformities", "effectiveness_evidence_reference")
    op.drop_column("nonconformities", "effectiveness_outcome")
    op.drop_column("nonconformities", "effectiveness_verified_at")
    op.drop_column("nonconformities", "effectiveness_verified_by")
    op.drop_column("nonconformities", "due_at")
