"""Track dispatch starts so interrupted notification sends can be recovered."""
from alembic import op
import sqlalchemy as sa

revision = "0012_notif_attempts"
down_revision = "0011_notifications"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.add_column("notification_deliveries", sa.Column("attempt_started_at", sa.DateTime(timezone=True), nullable=True))

def downgrade() -> None:
    op.drop_column("notification_deliveries", "attempt_started_at")
