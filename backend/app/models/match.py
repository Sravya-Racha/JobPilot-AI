import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, JSON, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CandidateJobMatch(Base):
    __tablename__ = "candidate_job_matches"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_candidate_job_match_user_job"),
        CheckConstraint("eligibility_status IN ('ELIGIBLE', 'INELIGIBLE', 'NEEDS_REVIEW')", name="ck_candidate_job_match_status"),
        CheckConstraint("candidate_review_status IN ('new', 'reviewed', 'interested', 'not_interested')", name="ck_candidate_job_review_status"),
        Index("ix_candidate_job_matches_user_status_score", "user_id", "eligibility_status", "match_score"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False)
    eligibility_status: Mapped[str] = mapped_column(String(20), nullable=False)
    match_score: Mapped[float | None] = mapped_column(Float)
    matched_skills: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    missing_skills: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    explanations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    score_components: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    candidate_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    job_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    current_evaluation_key: Mapped[str] = mapped_column(String(64), nullable=False)
    engine_version: Mapped[str] = mapped_column(String(40), nullable=False)
    candidate_review_status: Mapped[str] = mapped_column(String(20), nullable=False, default="new", server_default="new")
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    user = relationship("User")
    job = relationship("Job")
    evaluations: Mapped[list["EligibilityEvaluation"]] = relationship(back_populates="match", cascade="all, delete-orphan")


class EligibilityEvaluation(Base):
    __tablename__ = "eligibility_evaluations"
    __table_args__ = (
        UniqueConstraint("match_id", "evaluation_key", name="uq_eligibility_evaluation_fingerprint"),
        CheckConstraint("status IN ('ELIGIBLE', 'INELIGIBLE', 'NEEDS_REVIEW')", name="ck_eligibility_evaluation_status"),
        Index("ix_eligibility_evaluations_match_created", "match_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    match_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("candidate_job_matches.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    criteria: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    candidate_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    job_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_version: Mapped[str] = mapped_column(String(40), nullable=False)
    evaluation_key: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    match: Mapped[CandidateJobMatch] = relationship(back_populates="evaluations")
    score_breakdown: Mapped[list["MatchScoreBreakdown"]] = relationship(back_populates="evaluation", cascade="all, delete-orphan")


class MatchScoreBreakdown(Base):
    __tablename__ = "match_score_breakdowns"
    __table_args__ = (
        UniqueConstraint("evaluation_id", "dimension", name="uq_match_score_dimension"),
        CheckConstraint("weight >= 0 AND weight <= 1", name="ck_match_score_weight"),
        CheckConstraint("score IS NULL OR (score >= 0 AND score <= 100)", name="ck_match_score_component_score"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    evaluation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("eligibility_evaluations.id", ondelete="CASCADE"), nullable=False)
    dimension: Mapped[str] = mapped_column(String(40), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    score: Mapped[float | None] = mapped_column(Float)
    weighted_score: Mapped[float | None] = mapped_column(Float)
    explanation: Mapped[str] = mapped_column(String(1000), nullable=False)
    data_available: Mapped[bool] = mapped_column(nullable=False, default=True, server_default="true")
    evaluation: Mapped[EligibilityEvaluation] = relationship(back_populates="score_breakdown")
