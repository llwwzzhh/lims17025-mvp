"""Allow internal escalation evidence on customer report notice follow-ups."""

from alembic import op

revision = "0156_opto_notice_escalation_events"
down_revision = "0155_opto_import_source_row_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_lab_opto_notice_followup_event_payload",
        "laboratory_optocoupler_report_notice_follow_up_events",
        type_="check",
    )
    op.create_check_constraint(
        "ck_lab_opto_notice_followup_event_payload",
        "laboratory_optocoupler_report_notice_follow_up_events",
        "(event_type = 'opened' AND response_due_at IS NOT NULL AND evidence_reference IS NULL) "
        "OR (event_type IN ('acknowledged', 'disputed', 'escalated') "
        "AND response_due_at IS NULL AND evidence_reference IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_lab_opto_notice_followup_event_payload",
        "laboratory_optocoupler_report_notice_follow_up_events",
        type_="check",
    )
    op.create_check_constraint(
        "ck_lab_opto_notice_followup_event_payload",
        "laboratory_optocoupler_report_notice_follow_up_events",
        "(event_type = 'opened' AND response_due_at IS NOT NULL AND evidence_reference IS NULL) "
        "OR (event_type IN ('acknowledged', 'disputed') "
        "AND response_due_at IS NULL AND evidence_reference IS NOT NULL)",
    )
