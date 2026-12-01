"""Add controlled document required-reading assignments."""
from alembic import op
import sqlalchemy as sa
revision="0081_document_read_assignments"
down_revision="0080_environmental_condition_monitoring"
branch_labels=None
depends_on=None
def upgrade():
 op.create_table("document_read_assignments",
  sa.Column("id",sa.Integer(),primary_key=True),sa.Column("document_version_id",sa.Integer(),sa.ForeignKey("document_versions.id",ondelete="RESTRICT"),nullable=False),
  sa.Column("user_id",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),sa.Column("assigned_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),
  sa.Column("due_at",sa.DateTime(timezone=True)),sa.Column("status",sa.String(24),nullable=False),sa.Column("acknowledged_at",sa.DateTime(timezone=True)),
  sa.Column("acknowledgement_text",sa.Text()),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
  sa.UniqueConstraint("document_version_id","user_id",name="uq_document_read_assignment_version_user"))
 for name,col in [("document_version_id","document_version_id"),("user_id","user_id"),("status","status")]:
  op.create_index(f"ix_document_read_assignments_{name}","document_read_assignments",[col])
 op.create_table("document_read_assignment_events",
  sa.Column("id",sa.Integer(),primary_key=True),sa.Column("assignment_id",sa.Integer(),sa.ForeignKey("document_read_assignments.id",ondelete="RESTRICT"),nullable=False),
  sa.Column("event_type",sa.String(40),nullable=False),sa.Column("details",sa.JSON(),nullable=False),
  sa.Column("actor_id",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
 op.create_index("ix_document_read_assignment_events_assignment_id","document_read_assignment_events",["assignment_id"])
def downgrade():
 op.drop_index("ix_document_read_assignment_events_assignment_id",table_name="document_read_assignment_events")
 op.drop_table("document_read_assignment_events")
 for name in ["status","user_id","document_version_id"]:op.drop_index(f"ix_document_read_assignments_{name}",table_name="document_read_assignments")
 op.drop_table("document_read_assignments")
