"""Store the exact candidate-proposed values shown for human approval."""
from alembic import op
import sqlalchemy as sa

revision = "0008_agent_approval_proposals"
down_revision = "0007_agent_workflows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_approvals", sa.Column("proposal_data", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_approvals", "proposal_data")
