"""In-app notifications, channel preferences, and delivery outbox."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0011_notifications"
down_revision = "0010_application_reminders"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table("notification_preferences",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("email_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("whatsapp_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("in_app_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("category_preferences", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("quiet_hours_start", sa.Time()), sa.Column("quiet_hours_end", sa.Time()),
        sa.Column("timezone", sa.String(80), nullable=False, server_default="UTC"),
        sa.Column("whatsapp_phone", sa.String(20)),
        sa.Column("whatsapp_opted_in", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("whatsapp_consent_at", sa.DateTime(timezone=True)),
        sa.Column("whatsapp_revoked_at", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("whatsapp_opted_in = false OR whatsapp_phone IS NOT NULL", name="ck_notification_whatsapp_consent_phone"))
    op.create_table("notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("notification_type", sa.String(60), nullable=False),
        sa.Column("title", sa.String(200), nullable=False), sa.Column("message", sa.String(2000), nullable=False),
        sa.Column("related_entity_type", sa.String(40)), sa.Column("related_entity_id", postgresql.UUID(as_uuid=True)),
        sa.Column("priority", sa.String(15), nullable=False, server_default="normal"),
        sa.Column("read_at", sa.DateTime(timezone=True)), sa.Column("dedupe_key", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", "dedupe_key", name="uq_notifications_user_dedupe"),
        sa.CheckConstraint("priority IN ('low','normal','high','urgent')", name="ck_notifications_priority"))
    op.create_index("ix_notifications_user_created", "notifications", ["user_id", "created_at"])
    op.create_index("ix_notifications_user_unread", "notifications", ["user_id", "read_at"])
    op.create_index("ix_notifications_expiry", "notifications", ["expires_at"])
    op.create_table("notification_deliveries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("notification_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("delivery_status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("provider_reference", sa.String(200)), sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True)),
        sa.Column("last_error", sa.Text()), sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("notification_id", "channel", name="uq_notification_delivery_channel"),
        sa.CheckConstraint("channel IN ('email','whatsapp','in_app')", name="ck_notification_delivery_channel"),
        sa.CheckConstraint("delivery_status IN ('queued','sending','sent','delivered','failed','skipped')", name="ck_notification_delivery_status"))
    op.create_index("ix_notification_deliveries_dispatch", "notification_deliveries", ["delivery_status", "created_at"])

def downgrade() -> None:
    op.drop_index("ix_notification_deliveries_dispatch", table_name="notification_deliveries")
    op.drop_table("notification_deliveries")
    op.drop_index("ix_notifications_expiry", table_name="notifications")
    op.drop_index("ix_notifications_user_unread", table_name="notifications")
    op.drop_index("ix_notifications_user_created", table_name="notifications")
    op.drop_table("notifications")
    op.drop_table("notification_preferences")
