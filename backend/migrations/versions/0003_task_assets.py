"""Associate uploaded originals with their stable numbers in a generation task."""

import sqlalchemy as sa
from alembic import op

revision = "0003_task_assets"
down_revision = "0002_task_inputs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "generation_task_assets",
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("asset_number", sa.SmallInteger(), nullable=False),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("task_id", "asset_number"),
        sa.ForeignKeyConstraint(["task_id"], ["generation_tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"], ondelete="CASCADE"),
        sa.CheckConstraint("asset_number BETWEEN 1 AND 5", name="ck_task_assets_number"),
    )


def downgrade() -> None:
    op.drop_table("generation_task_assets")
