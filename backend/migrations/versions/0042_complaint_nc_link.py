"""Link independent laboratory complaints to nonconformity records."""
from alembic import op
import sqlalchemy as sa

revision = "0042_complaint_nc_link"
down_revision = "0041_nc_risk_level"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Reconcile installations whose migration history contains the merge revision
    # but whose complaint tables were not materialized (legacy branch histories).
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    if "laboratory_complaints" not in existing_tables:
        op.create_table(
            "laboratory_complaints",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("complaint_code", sa.String(80), nullable=False, unique=True),
            sa.Column("customer_id", sa.Integer(), sa.ForeignKey("customers.id"), nullable=False),
            sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=True),
            sa.Column("report_id", sa.Integer(), sa.ForeignKey("reports.id"), nullable=True),
            sa.Column("laboratory_report_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_reports.id"), nullable=True),
            sa.Column("source", sa.String(30), nullable=False),
            sa.Column("subject", sa.String(240), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("status", sa.String(30), nullable=False, server_default="received"),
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
            sa.Column("response_delivery_method", sa.String(40), nullable=True),
            sa.Column("response_evidence_reference", sa.String(500), nullable=True),
            sa.Column("closure_notes", sa.Text(), nullable=True),
            sa.Column("closed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        for col in ("complaint_code", "customer_id", "sample_id", "report_id", "laboratory_report_id", "source", "status"):
            op.create_index(f"ix_laboratory_complaints_{col}", "laboratory_complaints", [col])
    if "laboratory_complaint_events" not in existing_tables:
        op.create_table(
            "laboratory_complaint_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("complaint_id", sa.Integer(), sa.ForeignKey("laboratory_complaints.id", ondelete="CASCADE"), nullable=False),
            sa.Column("action", sa.String(40), nullable=False),
            sa.Column("from_status", sa.String(30), nullable=True),
            sa.Column("to_status", sa.String(30), nullable=False),
            sa.Column("notes", sa.Text(), nullable=False),
            sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_laboratory_complaint_events_complaint_id", "laboratory_complaint_events", ["complaint_id"])
        op.create_index("ix_laboratory_complaint_events_occurred_at", "laboratory_complaint_events", ["occurred_at"])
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
