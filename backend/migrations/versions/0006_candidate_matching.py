"""Add confirmed candidate matching data and eligibility/match persistence."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0006_candidate_matching"
down_revision = "0005_job_discovery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("candidate_profiles", sa.Column("location", sa.String(300), nullable=True))
    for name in ("skills", "projects", "internships", "work_experience", "certifications", "preferred_job_types", "preferred_locations"):
        op.add_column("candidate_profiles", sa.Column(name, sa.JSON(), nullable=True))
    op.add_column("candidate_profiles", sa.Column("salary_expectation_min", sa.Numeric(14, 2), nullable=True))
    op.add_column("candidate_profiles", sa.Column("salary_expectation_max", sa.Numeric(14, 2), nullable=True))
    op.add_column("candidate_profiles", sa.Column("experience_years", sa.Numeric(5, 2), nullable=True))
    op.add_column("candidate_profiles", sa.Column("date_of_birth", sa.Date(), nullable=True))
    op.add_column("candidate_profiles", sa.Column("nationality", sa.String(100), nullable=True))
    op.add_column("candidate_profiles", sa.Column("category", sa.String(40), nullable=True))
    op.add_column("resume_parse_results", sa.Column("confirmed_data", sa.JSON(), nullable=True))
    op.add_column("resume_parse_results", sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table("candidate_job_matches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("eligibility_status", sa.String(20), nullable=False), sa.Column("match_score", sa.Float()),
        sa.Column("matched_skills", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("missing_skills", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("explanations", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("score_components", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("candidate_fingerprint", sa.String(64), nullable=False), sa.Column("job_fingerprint", sa.String(64), nullable=False),
        sa.Column("current_evaluation_key", sa.String(64), nullable=False),
        sa.Column("engine_version", sa.String(40), nullable=False), sa.Column("candidate_review_status", sa.String(20), nullable=False, server_default="new"),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("user_id", "job_id", name="uq_candidate_job_match_user_job"),
        sa.CheckConstraint("eligibility_status IN ('ELIGIBLE', 'INELIGIBLE', 'NEEDS_REVIEW')", name="ck_candidate_job_match_status"),
        sa.CheckConstraint("candidate_review_status IN ('new', 'reviewed', 'interested', 'not_interested')", name="ck_candidate_job_review_status"))
    op.create_index("ix_candidate_job_matches_user_status_score", "candidate_job_matches", ["user_id", "eligibility_status", "match_score"])

    op.create_table("eligibility_evaluations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("match_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("candidate_job_matches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False), sa.Column("criteria", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("evidence", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("candidate_fingerprint", sa.String(64), nullable=False), sa.Column("job_fingerprint", sa.String(64), nullable=False),
        sa.Column("rule_version", sa.String(40), nullable=False), sa.Column("evaluation_key", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("match_id", "evaluation_key", name="uq_eligibility_evaluation_fingerprint"),
        sa.CheckConstraint("status IN ('ELIGIBLE', 'INELIGIBLE', 'NEEDS_REVIEW')", name="ck_eligibility_evaluation_status"))
    op.create_index("ix_eligibility_evaluations_match_created", "eligibility_evaluations", ["match_id", "created_at"])

    op.create_table("match_score_breakdowns",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("evaluation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("eligibility_evaluations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("dimension", sa.String(40), nullable=False), sa.Column("weight", sa.Float(), nullable=False),
        sa.Column("score", sa.Float()), sa.Column("weighted_score", sa.Float()), sa.Column("explanation", sa.String(1000), nullable=False),
        sa.Column("data_available", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.UniqueConstraint("evaluation_id", "dimension", name="uq_match_score_dimension"),
        sa.CheckConstraint("weight >= 0 AND weight <= 1", name="ck_match_score_weight"),
        sa.CheckConstraint("score IS NULL OR (score >= 0 AND score <= 100)", name="ck_match_score_component_score"))


def downgrade() -> None:
    op.drop_table("match_score_breakdowns")
    op.drop_index("ix_eligibility_evaluations_match_created", table_name="eligibility_evaluations")
    op.drop_table("eligibility_evaluations")
    op.drop_index("ix_candidate_job_matches_user_status_score", table_name="candidate_job_matches")
    op.drop_table("candidate_job_matches")
    op.drop_column("resume_parse_results", "confirmed_data")
    op.drop_column("resume_parse_results", "confirmed_at")
    for name in ("category", "nationality", "date_of_birth", "experience_years", "salary_expectation_max", "salary_expectation_min", "preferred_locations", "preferred_job_types", "certifications", "work_experience", "internships", "projects", "skills", "location"):
        op.drop_column("candidate_profiles", name)
