"""Create independent trial feedback and defect verification workflow."""
from alembic import op
import sqlalchemy as sa
revision="0247_laboratory_trial_feedback"
down_revision="0246_report_template_configuration"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("laboratory_trial_feedback",
        sa.Column("id",sa.Integer(),primary_key=True),
        sa.Column("feedback_code",sa.String(80),nullable=False),
        sa.Column("source",sa.String(30),nullable=False),
        sa.Column("trial_reference",sa.String(120)),
        sa.Column("module",sa.String(80),nullable=False),
        sa.Column("category",sa.String(40),nullable=False),
        sa.Column("title",sa.String(240),nullable=False),
        sa.Column("description",sa.Text(),nullable=False),
        sa.Column("reproduction_steps",sa.Text()),
        sa.Column("expected_result",sa.Text()),
        sa.Column("actual_result",sa.Text()),
        sa.Column("severity",sa.String(20),nullable=False),
        sa.Column("status",sa.String(30),nullable=False,server_default="submitted"),
        sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("assigned_to",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT")),
        sa.Column("defect_reference",sa.String(160)),
        sa.Column("fix_commit_sha",sa.String(64)),
        sa.Column("fix_version",sa.String(40)),
        sa.Column("resolution_notes",sa.Text()),
        sa.Column("verified_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT")),
        sa.Column("verified_at",sa.DateTime(timezone=True)),
        sa.Column("verification_result",sa.String(20)),
        sa.Column("verification_evidence",sa.Text()),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
        sa.UniqueConstraint("feedback_code",name="uq_laboratory_trial_feedback_code"),
        sa.CheckConstraint("source IN ('internal_trial','user_acceptance','pilot')",name="ck_trial_feedback_source"),
        sa.CheckConstraint("category IN ('bug','usability','workflow','data','security','performance','other')",name="ck_trial_feedback_category"),
        sa.CheckConstraint("severity IN ('low','medium','high','critical')",name="ck_trial_feedback_severity"),
        sa.CheckConstraint("status IN ('submitted','triaged','defect_open','not_a_defect','in_progress','ready_for_verification','verified','reopened','closed')",name="ck_trial_feedback_status"),
        sa.CheckConstraint("verification_result IS NULL OR verification_result IN ('passed','failed')",name="ck_trial_feedback_verification_result"),
    )
    op.create_index("ix_laboratory_trial_feedback_status","laboratory_trial_feedback",["status"])
    op.create_table("laboratory_trial_feedback_events",
        sa.Column("id",sa.Integer(),primary_key=True),
        sa.Column("feedback_id",sa.Integer(),sa.ForeignKey("laboratory_trial_feedback.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("action",sa.String(40),nullable=False),
        sa.Column("from_status",sa.String(30)),
        sa.Column("to_status",sa.String(30),nullable=False),
        sa.Column("notes",sa.Text(),nullable=False),
        sa.Column("actor_user_id",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("occurred_at",sa.DateTime(timezone=True),nullable=False,server_default=sa.func.now()),
    )
    op.create_index("ix_laboratory_trial_feedback_events_feedback_id","laboratory_trial_feedback_events",["feedback_id"])

def downgrade():
    op.drop_table("laboratory_trial_feedback_events")
    op.drop_index("ix_laboratory_trial_feedback_status",table_name="laboratory_trial_feedback")
    op.drop_table("laboratory_trial_feedback")
