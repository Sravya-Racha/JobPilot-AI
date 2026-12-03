"""Add normalized jobs, sources, recruitment detail, history and discovery runs."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005_job_discovery"
down_revision = "0004_resumes"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table("job_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False, unique=True),
        sa.Column("source_type", sa.String(40), nullable=False), sa.Column("base_url", sa.String(1000), nullable=False),
        sa.Column("category", sa.String(30), nullable=False), sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("config_metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("last_successful_discovery", sa.DateTime(timezone=True)), sa.Column("last_error", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
    op.create_index("ix_job_sources_enabled_type", "job_sources", ["enabled", "source_type"])
    op.create_table("jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("title", sa.String(300), nullable=False),
        sa.Column("organization", sa.String(300), nullable=False), sa.Column("description", sa.Text()),
        sa.Column("job_type", sa.String(60)), sa.Column("employment_type", sa.String(60)), sa.Column("location", sa.String(300)),
        sa.Column("workplace_type", sa.String(30)), sa.Column("required_skills", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("preferred_skills", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("experience_requirements", sa.JSON()), sa.Column("education_requirements", sa.JSON()),
        sa.Column("salary_min", sa.Numeric(14, 2)), sa.Column("salary_max", sa.Numeric(14, 2)),
        sa.Column("application_url", sa.String(2000)), sa.Column("source_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("job_sources.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("external_job_id", sa.String(500), nullable=False), sa.Column("source_url", sa.String(2000), nullable=False),
        sa.Column("publication_date", sa.DateTime(timezone=True)), sa.Column("application_deadline", sa.DateTime(timezone=True)),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("status", sa.String(30), nullable=False, server_default="open"), sa.Column("category", sa.String(30), nullable=False),
        sa.Column("content_fingerprint", sa.String(64), nullable=False), sa.Column("source_metadata", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("source_id", "external_job_id", name="uq_jobs_source_external_id"))
    for name, cols in [("ix_jobs_category_published", ["category", "publication_date"]), ("ix_jobs_location", ["location"]), ("ix_jobs_status", ["status"]), ("ix_jobs_fingerprint", ["content_fingerprint"])]:
        op.create_index(name, "jobs", cols)
    op.create_table("government_recruitments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("recruiting_body", sa.String(300)), sa.Column("examination_name", sa.String(300)), sa.Column("advertisement_number", sa.String(160)),
        sa.Column("vacancy_count", sa.Integer()), sa.Column("age_limit", sa.JSON()), sa.Column("category_relaxations", sa.JSON()),
        sa.Column("qualification_requirements", sa.JSON()), sa.Column("application_start_date", sa.DateTime(timezone=True)),
        sa.Column("application_deadline", sa.DateTime(timezone=True)), sa.Column("official_notification_url", sa.String(2000)),
        sa.Column("official_document_url", sa.String(2000)), sa.Column("examination_dates", sa.JSON()), sa.Column("selection_process", sa.JSON()),
        sa.Column("evidence", sa.JSON(), nullable=False, server_default=sa.text("'{}'")), sa.Column("review_required", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table("job_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("job_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("content_fingerprint", sa.String(64), nullable=False), sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")))
    op.create_index("ix_job_history_job_id", "job_history", ["job_id"])
    op.create_table("discovery_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True), sa.Column("source_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("job_sources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"), sa.Column("trigger", sa.String(20), nullable=False, server_default="scheduled"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")), sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("discovered_count", sa.Integer(), nullable=False, server_default="0"), sa.Column("created_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_count", sa.Integer(), nullable=False, server_default="0"), sa.Column("error_message", sa.String(500)))
    op.create_index("ix_discovery_runs_source_started", "discovery_runs", ["source_id", "started_at"])

def downgrade() -> None:
    op.drop_index("ix_discovery_runs_source_started", table_name="discovery_runs")
    op.drop_table("discovery_runs")
    op.drop_index("ix_job_history_job_id", table_name="job_history")
    op.drop_table("job_history")
    op.drop_table("government_recruitments")
    for name in ("ix_jobs_fingerprint", "ix_jobs_status", "ix_jobs_location", "ix_jobs_category_published"):
        op.drop_index(name, table_name="jobs")
    op.drop_table("jobs")
    op.drop_index("ix_job_sources_enabled_type", table_name="job_sources")
    op.drop_table("job_sources")
