"""Merge independent laboratory customer testing and complaint workflow migrations."""
revision = "0033_merge_independent_lab_workflows"
down_revision = (
    "0032_laboratory_opto_tests",
    "0032_laboratory_complaints",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
