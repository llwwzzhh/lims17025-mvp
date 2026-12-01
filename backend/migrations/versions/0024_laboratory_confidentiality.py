"""Create independent laboratory confidentiality records."""
from alembic import op
import sqlalchemy as sa

revision = "0024_lab_confidentiality"
down_revision = "0023_lab_impartiality"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_confidentiality_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("record_code", sa.String(length=80), nullable=False),
        sa.Column("record_type", sa.String(length=50), nullable=False),
        sa.Column("subject_name", sa.String(length=240), nullable=False),
        sa.Column("subject_reference", sa.String(length=160), nullable=True),
        sa.Column("information_scope", sa.Text(), nullable=False),
        sa.Column("purpose_or_legal_basis", sa.Text(), nullable=True),
        sa.Column("evidence_reference", sa.String(length=500), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=30), server_default="draft", nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("record_code", name="uq_laboratory_confidentiality_record_code"),
    )
    op.create_index("ix_laboratory_confidentiality_records_record_code", "laboratory_confidentiality_records", ["record_code"])
    op.create_index("ix_laboratory_confidentiality_records_record_type", "laboratory_confidentiality_records", ["record_type"])
    op.create_index("ix_laboratory_confidentiality_records_status", "laboratory_confidentiality_records", ["status"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_confidentiality_records_status", table_name="laboratory_confidentiality_records")
    op.drop_index("ix_laboratory_confidentiality_records_record_type", table_name="laboratory_confidentiality_records")
    op.drop_index("ix_laboratory_confidentiality_records_record_code", table_name="laboratory_confidentiality_records")
    op.drop_table("laboratory_confidentiality_records")
