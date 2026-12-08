"""Store generation task inputs on the task row.

Before this migration the Create route parked the prompt and the uploaded asset key on
the game row (description / cover_key). Those fields now belong to the task, so an
in-flight or failed task keeps its own inputs and the game row only ever holds
generated metadata.
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_task_inputs"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # server_default keeps existing rows valid; older tasks simply have an empty prompt.
    op.add_column(
        "generation_tasks",
        sa.Column("prompt", sa.Text(), nullable=False, server_default=sa.text("''")),
    )
    op.add_column("generation_tasks", sa.Column("input_asset_key", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("generation_tasks", "input_asset_key")
    op.drop_column("generation_tasks", "prompt")
