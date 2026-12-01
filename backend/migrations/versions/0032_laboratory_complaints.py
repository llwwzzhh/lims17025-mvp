"""Add independent laboratory complaint and appeal workflow."""
from alembic import op
import sqlalchemy as sa

revision = "0032_laboratory_complaints"
down_revision = "0031_sample_retention"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_complaints",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("complaint_code", sa.String(length=80), nullable=False),
        sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=True),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("reports.id"), nullable=True),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("subject", sa.String(length=240), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="received"),
        sa.Column("assigned_to", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("investigation_summary", sa.Text(), nullable=True),
        sa.Column("root_cause", sa.Text(), nullable=True),
        sa.Column("corrective_action", sa.Text(), nullable=True),
        sa.Column("proposed_response", sa.Text(), nullable=True),
        sa.Column("response_reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("response_reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("response_review_notes", sa.Text(), nullable=True),
        sa.Column("response_sent_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("response_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("response_delivery_method", sa.String(length=40), nullable=True),
        sa.Column("response_evidence_reference", sa.String(length=500), nullable=True),
        sa.Column("closure_notes", sa.Text(), nullable=True),
        sa.Column("closed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("complaint_code", name="uq_laboratory_complaint_code"),
    )
    for col in ("complaint_code", "customer_id", "sample_id", "report_id", "source", "status"):
        op.create_index(f"ix_laboratory_complaints_{col}", "laboratory_complaints", [col])
    op.create_table(
        "laboratory_complaint_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("complaint_id", sa.Integer(), sa.ForeignKey("laboratory_complaints.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("from_status", sa.String(length=30), nullable=True),
        sa.Column("to_status", sa.String(length=30), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_laboratory_complaint_events_complaint_id", "laboratory_complaint_events", ["complaint_id"])
    op.create_index("ix_laboratory_complaint_events_occurred_at", "laboratory_complaint_events", ["occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_complaint_events_occurred_at", table_name="laboratory_complaint_events")
    op.drop_index("ix_laboratory_complaint_events_complaint_id", table_name="laboratory_complaint_events")
    op.drop_table("laboratory_complaint_events")
    for col in ("status", "source", "report_id", "sample_id", "customer_id", "complaint_code"):
        op.drop_index(f"ix_laboratory_complaints_{col}", table_name="laboratory_complaints")
    op.drop_table("laboratory_complaints")
