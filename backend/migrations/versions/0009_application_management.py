"""Application lifecycle, drafts, events and exact-payload approvals."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009_application_management"
down_revision = "0008_agent_approval_proposals"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table("job_applications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("jobs.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("selected_resume_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("resumes.id", ondelete="SET NULL")),
        sa.Column("status", sa.String(30), nullable=False, server_default="SAVED"),
        sa.Column("application_source", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("external_application_reference", sa.String(300)), sa.Column("application_url", sa.String(2000)),
        sa.Column("applied_at", sa.DateTime(timezone=True)), sa.Column("notes", sa.Text()),
        sa.Column("duplicate_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('SAVED','DRAFT','PENDING_REVIEW','APPROVED','SUBMITTED','UNDER_REVIEW','ASSESSMENT','INTERVIEW','OFFER','REJECTED','WITHDRAWN','EXPIRED')", name="ck_job_applications_status"),
        sa.CheckConstraint("application_source IN ('manual','structured')", name="ck_job_applications_source"))
    op.create_index("ix_job_applications_user_status_updated", "job_applications", ["user_id", "status", "updated_at"])
    op.create_index("uq_job_applications_user_job_active", "job_applications", ["user_id", "job_id"], unique=True, postgresql_where=sa.text("deleted_at IS NULL AND duplicate_allowed = false"))
    op.create_table("application_drafts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("job_applications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False), sa.Column("answers", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("customized_resume_reference", sa.String(500)), sa.Column("cover_letter", sa.Text()),
        sa.Column("validation_status", sa.String(20), nullable=False, server_default="DRAFT"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("application_id", "version", name="uq_application_draft_version"),
        sa.CheckConstraint("validation_status IN ('PREPARING','DRAFT','VALID','NEEDS_REVIEW','INVALID')", name="ck_application_draft_validation"))
    op.create_index("ix_application_drafts_application_id", "application_drafts", ["application_id"])
    op.create_table("application_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("job_applications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_type", sa.String(50), nullable=False), sa.Column("previous_status", sa.String(30)), sa.Column("new_status", sa.String(30)),
        sa.Column("description", sa.String(1000), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("evidence", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))
    op.create_index("ix_application_events_application_created", "application_events", ["application_id", "created_at"])
    op.create_table("application_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("application_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("job_applications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("draft_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("application_drafts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("payload_fingerprint", sa.String(64), nullable=False), sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False), sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('PENDING','APPROVED','REJECTED','EXPIRED','INVALIDATED')", name="ck_application_approvals_status"))
    op.create_index("ix_application_approvals_application", "application_approvals", ["application_id", "created_at"])

def downgrade() -> None:
    op.drop_table("application_approvals")
    op.drop_index("ix_application_events_application_created", table_name="application_events")
    op.drop_table("application_events")
    op.drop_index("ix_application_drafts_application_id", table_name="application_drafts")
    op.drop_table("application_drafts")
    op.drop_index("uq_job_applications_user_job_active", table_name="job_applications")
    op.drop_index("ix_job_applications_user_status_updated", table_name="job_applications")
    op.drop_table("job_applications")
