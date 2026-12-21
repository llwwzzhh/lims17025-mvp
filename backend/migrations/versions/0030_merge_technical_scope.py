"""Merge independent laboratory technical scope into the workflow migration graph."""
revision = "0030_merge_technical_scope"
down_revision = (
    "0029_merge_laboratory_workflows",
    "0028_laboratory_technical_scope",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
