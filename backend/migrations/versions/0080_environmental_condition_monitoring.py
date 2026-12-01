"""Add controlled environmental condition limits and immutable readings."""
from alembic import op
import sqlalchemy as sa
revision="0080_environmental_condition_monitoring"
down_revision="0079_audit_finding_nc_links"
branch_labels=None
depends_on=None
def upgrade():
 op.create_table("environmental_condition_limits",
  sa.Column("id",sa.Integer(),primary_key=True),sa.Column("limit_code",sa.String(80),nullable=False,unique=True),
  sa.Column("location",sa.String(160),nullable=False),sa.Column("parameter",sa.String(80),nullable=False),sa.Column("unit",sa.String(40),nullable=False),
  sa.Column("minimum_value",sa.Float()),sa.Column("maximum_value",sa.Float()),sa.Column("effective_from",sa.DateTime(timezone=True),nullable=False),
  sa.Column("effective_until",sa.DateTime(timezone=True)),sa.Column("method_reference",sa.Text(),nullable=False),sa.Column("status",sa.String(24),nullable=False),
  sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),sa.Column("reviewed_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT")),
  sa.Column("reviewed_at",sa.DateTime(timezone=True)),sa.Column("review_conclusion",sa.Text()),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
 for name,col in [("limit_code","limit_code"),("location","location"),("parameter","parameter"),("status","status")]:
  op.create_index(f"ix_environmental_condition_limits_{name}","environmental_condition_limits",[col])
 op.create_table("environmental_condition_readings",
  sa.Column("id",sa.Integer(),primary_key=True),sa.Column("limit_id",sa.Integer(),sa.ForeignKey("environmental_condition_limits.id",ondelete="RESTRICT"),nullable=False),
  sa.Column("measured_value",sa.Float(),nullable=False),sa.Column("measured_at",sa.DateTime(timezone=True),nullable=False),sa.Column("instrument_reference",sa.String(160),nullable=False),
  sa.Column("notes",sa.Text()),sa.Column("within_limits",sa.Boolean(),nullable=False),
  sa.Column("nonconformity_id",sa.Integer(),sa.ForeignKey("nonconformities.id",ondelete="RESTRICT")),
  sa.Column("recorded_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),sa.Column("recorded_at",sa.DateTime(timezone=True),nullable=False))
 for name,col in [("limit_id","limit_id"),("measured_at","measured_at"),("within_limits","within_limits"),("nonconformity_id","nonconformity_id")]:
  op.create_index(f"ix_environmental_condition_readings_{name}","environmental_condition_readings",[col])
def downgrade():
 for name in ["nonconformity_id","within_limits","measured_at","limit_id"]:op.drop_index(f"ix_environmental_condition_readings_{name}",table_name="environmental_condition_readings")
 op.drop_table("environmental_condition_readings")
 for name in ["status","parameter","location","limit_code"]:op.drop_index(f"ix_environmental_condition_limits_{name}",table_name="environmental_condition_limits")
 op.drop_table("environmental_condition_limits")
