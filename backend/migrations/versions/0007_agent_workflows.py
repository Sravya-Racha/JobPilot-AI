"""Persist LangGraph workflows, user-visible events, and approval decisions."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007_agent_workflows"
down_revision = "0006_candidate_matching"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_workflows",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("task_text", sa.Text(), nullable=False),
        sa.Column("intent", sa.String(50)),
        sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column("current_node", sa.String(60)),
        sa.Column("celery_task_id", sa.String(64)),
        sa.Column("idempotency_key", sa.String(128)),
        sa.Column("input_data", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("output_data", sa.JSON()),
        sa.Column("error_code", sa.String(60)),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_agent_workflows_user_idempotency"),
        sa.CheckConstraint("status IN ('queued', 'running', 'waiting_approval', 'retrying', 'completed', 'failed', 'cancelled')", name="ck_agent_workflows_status"),
    )
    op.create_index("ix_agent_workflows_user_created", "agent_workflows", ["user_id", "created_at"])

    op.create_table(
        "agent_workflow_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workflow_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("agent_workflows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("node", sa.String(60), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_agent_workflow_events_workflow_created", "agent_workflow_events", ["workflow_id", "created_at"])

    op.create_table(
        "agent_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("workflow_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("agent_workflows.id", ondelete="CASCADE"), nullable=False),
        sa.Column("approval_type", sa.String(50), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("request_summary", sa.String(500), nullable=False),
        sa.Column("decision_notes", sa.String(500)),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("approval_type IN ('resume_modification', 'sensitive_profile_change', 'application_preparation', 'future_submission_authorization')", name="ck_agent_approvals_type"),
        sa.CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_agent_approvals_status"),
    )
    op.create_index("ix_agent_approvals_workflow_status", "agent_approvals", ["workflow_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_agent_approvals_workflow_status", table_name="agent_approvals")
    op.drop_table("agent_approvals")
    op.drop_index("ix_agent_workflow_events_workflow_created", table_name="agent_workflow_events")
    op.drop_table("agent_workflow_events")
    op.drop_index("ix_agent_workflows_user_created", table_name="agent_workflows")
    op.drop_table("agent_workflows")
