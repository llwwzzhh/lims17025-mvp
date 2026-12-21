"""Add measurement uncertainty assessments."""
from alembic import op
import sqlalchemy as sa
revision="0078_measurement_uncertainty"
down_revision="0077_method_validation"
branch_labels=None
depends_on=None
def upgrade():
 op.create_table("measurement_uncertainty_assessments",
  sa.Column("id",sa.Integer(),primary_key=True),
  sa.Column("assessment_code",sa.String(80),nullable=False,unique=True),
  sa.Column("method_validation_id",sa.Integer(),sa.ForeignKey("method_validations.id",ondelete="RESTRICT"),nullable=False),
  sa.Column("measurand",sa.String(200),nullable=False),sa.Column("measurement_range",sa.String(200),nullable=False),sa.Column("unit",sa.String(40),nullable=False),
  sa.Column("budget_components",sa.JSON(),nullable=False),sa.Column("combined_standard_uncertainty",sa.Float(),nullable=False),
  sa.Column("coverage_factor",sa.Float(),nullable=False),sa.Column("expanded_uncertainty",sa.Float(),nullable=False),sa.Column("confidence_level",sa.String(40),nullable=False),
  sa.Column("decision_rule",sa.Text(),nullable=False),sa.Column("status",sa.String(24),nullable=False),sa.Column("conclusion",sa.Text()),
  sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),sa.Column("reviewed_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT")),
  sa.Column("reviewed_at",sa.DateTime(timezone=True)),sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
 for name,col in [("assessment_code","assessment_code"),("method_validation_id","method_validation_id"),("status","status")]:
  op.create_index(f"ix_measurement_uncertainty_assessments_{name}","measurement_uncertainty_assessments",[col])
def downgrade():
 for name in ["status","method_validation_id","assessment_code"]:op.drop_index(f"ix_measurement_uncertainty_assessments_{name}",table_name="measurement_uncertainty_assessments")
 op.drop_table("measurement_uncertainty_assessments")
