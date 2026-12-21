"""Link report disputes to the controlled complaint/NCR/CAPA workflow."""

from alembic import op
import sqlalchemy as sa

revision = "0145_opto_dispute_quality_links"
down_revision = "0144_opto_notice_follow_up_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_optocoupler_report_dispute_quality_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("follow_up_event_id", sa.Integer(), sa.ForeignKey(
            "laboratory_optocoupler_report_notice_follow_up_events.id", ondelete="RESTRICT"
        ), nullable=False),
        sa.Column("complaint_id", sa.Integer(), sa.ForeignKey(
            "laboratory_complaints.id", ondelete="RESTRICT"
        ), nullable=False),
        sa.Column("nonconformity_id", sa.Integer(), sa.ForeignKey(
            "nonconformities.id", ondelete="RESTRICT"
        ), nullable=True),
        sa.Column("capa_action_id", sa.Integer(), sa.ForeignKey(
            "capa_actions.id", ondelete="RESTRICT"
        ), nullable=True),
        sa.Column("linkage_reason", sa.Text(), nullable=False),
        sa.Column("linked_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "capa_action_id IS NULL OR nonconformity_id IS NOT NULL",
            name="ck_lab_opto_dispute_capa_requires_nc",
        ),
        sa.UniqueConstraint("follow_up_event_id", name="uq_lab_opto_dispute_quality_event"),
    )
    op.create_index(
        "ix_lab_opto_dispute_quality_complaint",
        "laboratory_optocoupler_report_dispute_quality_links", ["complaint_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_lab_opto_dispute_quality_complaint",
        table_name="laboratory_optocoupler_report_dispute_quality_links",
    )
    op.drop_table("laboratory_optocoupler_report_dispute_quality_links")
