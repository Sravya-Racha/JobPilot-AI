"""Persist generated application deadline reminders."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0010_application_reminders"
down_revision = "0009_application_management"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table("application_reminders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("job_applications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reminder_type", sa.String(30), nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("application_id", "reminder_type", name="uq_application_reminder_type"))
    op.create_index("ix_application_reminders_scheduled", "application_reminders", ["scheduled_for"])

def downgrade() -> None:
    op.drop_index("ix_application_reminders_scheduled", table_name="application_reminders")
    op.drop_table("application_reminders")
