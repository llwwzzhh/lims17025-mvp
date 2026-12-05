"""Record customer acknowledgement and dispute evidence for report notices."""

from alembic import op
import sqlalchemy as sa

revision = "0144_opto_notice_follow_up_events"
down_revision = "0143_method_change_transition_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_optocoupler_report_notice_follow_up_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("notice_id", sa.Integer(), sa.ForeignKey(
            "laboratory_optocoupler_report_notices.id", ondelete="RESTRICT"
        ), nullable=False),
        sa.Column("event_type", sa.String(length=20), nullable=False),
        sa.Column("response_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("evidence_reference", sa.String(length=1000), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(event_type = 'opened' AND response_due_at IS NOT NULL AND evidence_reference IS NULL) "
            "OR (event_type IN ('acknowledged', 'disputed') AND response_due_at IS NULL "
            "AND evidence_reference IS NOT NULL)",
            name="ck_lab_opto_notice_followup_event_payload",
        ),
    )
    op.create_index(
        "ix_lab_opto_notice_followup_notice",
        "laboratory_optocoupler_report_notice_follow_up_events",
        ["notice_id", "id"],
    )
    op.create_index(
        "ix_laboratory_optocoupler_report_notice_follow_up_events_notice_id",
        "laboratory_optocoupler_report_notice_follow_up_events",
        ["notice_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_laboratory_optocoupler_report_notice_follow_up_events_notice_id",
        table_name="laboratory_optocoupler_report_notice_follow_up_events",
    )
    op.drop_index(
        "ix_lab_opto_notice_followup_notice",
        table_name="laboratory_optocoupler_report_notice_follow_up_events",
    )
    op.drop_table("laboratory_optocoupler_report_notice_follow_up_events")
