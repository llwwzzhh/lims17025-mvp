"""Add controlled method change impact assessments."""
from alembic import op
import sqlalchemy as sa
revision="0082_method_change_impact"
down_revision="0081_document_read_assignments"
branch_labels=None
depends_on=None
def upgrade():
 op.create_table("method_change_impact_assessments",
  sa.Column("id",sa.Integer(),primary_key=True),sa.Column("change_code",sa.String(80),nullable=False,unique=True),
  sa.Column("method_document_id",sa.Integer(),sa.ForeignKey("controlled_documents.id",ondelete="RESTRICT"),nullable=False),
  sa.Column("from_version",sa.String(40),nullable=False),sa.Column("to_version",sa.String(40),nullable=False),
  sa.Column("change_summary",sa.Text(),nullable=False),sa.Column("technical_change_details",sa.JSON(),nullable=False),
  sa.Column("impact_evaluation",sa.Text(),nullable=False),sa.Column("evidence_references",sa.JSON(),nullable=False),
  sa.Column("affected_template_ids",sa.JSON(),nullable=False),sa.Column("affected_task_ids",sa.JSON(),nullable=False),sa.Column("affected_report_ids",sa.JSON(),nullable=False),
  sa.Column("proposed_disposition",sa.String(40)),sa.Column("review_conclusion",sa.Text()),sa.Column("status",sa.String(24),nullable=False),
  sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
  sa.Column("reviewed_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT")),sa.Column("reviewed_at",sa.DateTime(timezone=True)))
 op.create_index("ix_method_change_impact_assessments_change_code","method_change_impact_assessments",["change_code"])
 op.create_index("ix_method_change_impact_assessments_method_document_id","method_change_impact_assessments",["method_document_id"])
 op.create_index("ix_method_change_impact_assessments_status","method_change_impact_assessments",["status"])
 op.create_index("ix_method_change_assessments_document_versions","method_change_impact_assessments",["method_document_id","from_version","to_version"])
 op.create_table("method_change_impact_events",
  sa.Column("id",sa.Integer(),primary_key=True),sa.Column("assessment_id",sa.Integer(),sa.ForeignKey("method_change_impact_assessments.id",ondelete="RESTRICT"),nullable=False),
  sa.Column("event_type",sa.String(40),nullable=False),sa.Column("details",sa.JSON(),nullable=False),
  sa.Column("actor_id",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
 op.create_index("ix_method_change_impact_events_assessment_id","method_change_impact_events",["assessment_id"])
def downgrade():
 op.drop_index("ix_method_change_impact_events_assessment_id",table_name="method_change_impact_events")
 op.drop_table("method_change_impact_events")
 op.drop_index("ix_method_change_assessments_document_versions",table_name="method_change_impact_assessments")
 for name in ["status","method_document_id","change_code"]:op.drop_index(f"ix_method_change_impact_assessments_{name}",table_name="method_change_impact_assessments")
 op.drop_table("method_change_impact_assessments")
