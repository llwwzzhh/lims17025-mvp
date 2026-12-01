"""Link internal audit nonconformity findings to formal NC/CAPA workflow."""
from alembic import op
import sqlalchemy as sa
revision="0079_audit_finding_nc_links"
down_revision="0078_measurement_uncertainty"
branch_labels=None
depends_on=None
def upgrade():
 op.create_table("audit_finding_nonconformity_links",
  sa.Column("id",sa.Integer(),primary_key=True),
  sa.Column("audit_id",sa.Integer(),sa.ForeignKey("internal_audits.id",ondelete="RESTRICT"),nullable=False),
  sa.Column("finding_code",sa.String(80),nullable=False),
  sa.Column("nonconformity_id",sa.Integer(),sa.ForeignKey("nonconformities.id",ondelete="RESTRICT"),nullable=False),
  sa.Column("linked_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),
  sa.Column("linked_at",sa.DateTime(timezone=True),nullable=False),
  sa.UniqueConstraint("audit_id","finding_code",name="uq_audit_finding_nc_link"),
  sa.UniqueConstraint("nonconformity_id",name="uq_audit_finding_nc_nonconformity"))
 op.create_index("ix_audit_finding_nonconformity_links_audit_id","audit_finding_nonconformity_links",["audit_id"])
 op.create_index("ix_audit_finding_nonconformity_links_nonconformity_id","audit_finding_nonconformity_links",["nonconformity_id"])
def downgrade():
 op.drop_index("ix_audit_finding_nonconformity_links_nonconformity_id",table_name="audit_finding_nonconformity_links")
 op.drop_index("ix_audit_finding_nonconformity_links_audit_id",table_name="audit_finding_nonconformity_links")
 op.drop_table("audit_finding_nonconformity_links")
