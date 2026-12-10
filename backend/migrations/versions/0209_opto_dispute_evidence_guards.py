"""Enforce customer notice follow-up and dispute linkage evidence constraints."""

from alembic import op

revision = "0209_opto_dispute_evidence_guards"
down_revision = "0208_ic_package_profile_source_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "ck_lab_opto_notice_followup_event_type",
        "laboratory_optocoupler_report_notice_follow_up_events",
        "event_type IN ('opened', 'acknowledged', 'disputed', 'escalated')",
    )
    op.drop_constraint(
        "ck_lab_opto_notice_followup_event_payload",
        "laboratory_optocoupler_report_notice_follow_up_events",
        type_="check",
    )
    op.create_check_constraint(
        "ck_lab_opto_notice_followup_event_payload",
        "laboratory_optocoupler_report_notice_follow_up_events",
        "(event_type = 'opened' AND response_due_at IS NOT NULL AND evidence_reference IS NULL) "
        "OR (event_type IN ('acknowledged', 'disputed', 'escalated') AND response_due_at IS NULL "
        "AND evidence_reference IS NOT NULL AND length(trim(evidence_reference)) >= 5)",
    )
    op.create_check_constraint(
        "ck_lab_opto_notice_followup_notes",
        "laboratory_optocoupler_report_notice_follow_up_events",
        "length(trim(notes)) >= 10",
    )
    op.create_check_constraint(
        "ck_lab_opto_dispute_link_reason",
        "laboratory_optocoupler_report_dispute_quality_links",
        "length(trim(linkage_reason)) >= 10",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_lab_opto_dispute_link_reason",
        "laboratory_optocoupler_report_dispute_quality_links",
        type_="check",
    )
    op.drop_constraint(
        "ck_lab_opto_notice_followup_notes",
        "laboratory_optocoupler_report_notice_follow_up_events",
        type_="check",
    )
    op.drop_constraint(
        "ck_lab_opto_notice_followup_event_payload",
        "laboratory_optocoupler_report_notice_follow_up_events",
        type_="check",
    )
    op.drop_constraint(
        "ck_lab_opto_notice_followup_event_type",
        "laboratory_optocoupler_report_notice_follow_up_events",
        type_="check",
    )
    op.create_check_constraint(
        "ck_lab_opto_notice_followup_event_payload",
        "laboratory_optocoupler_report_notice_follow_up_events",
        "(event_type = 'opened' AND response_due_at IS NOT NULL AND evidence_reference IS NULL) "
        "OR (event_type IN ('acknowledged', 'disputed', 'escalated') AND response_due_at IS NULL "
        "AND evidence_reference IS NOT NULL)",
    )
