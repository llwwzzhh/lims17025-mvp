"""Merge concurrent laboratory workflow migration branches."""
revision = "0029_merge_laboratory_workflows"
down_revision = (
    "0027_pkg_report_revisions",
    "0028_laboratory_capabilities",
    "0028_sample_aliquot",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    # All branch-specific schema changes are applied by their parent revisions.
    pass


def downgrade() -> None:
    # Branch-specific downgrades must be performed explicitly.
    pass
