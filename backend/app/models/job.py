import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class JobSource(Base):
    __tablename__ = "job_sources"
    __table_args__ = (Index("ix_job_sources_enabled_type", "enabled", "source_type"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    base_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    config_metadata: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default="{}")
    last_successful_discovery: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    jobs: Mapped[list["Job"]] = relationship(back_populates="source")
    runs: Mapped[list["DiscoveryRun"]] = relationship(back_populates="source", cascade="all, delete-orphan")


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("source_id", "external_job_id", name="uq_jobs_source_external_id"),
        Index("ix_jobs_category_published", "category", "publication_date"),
        Index("ix_jobs_location", "location"),
        Index("ix_jobs_status", "status"),
        Index("ix_jobs_fingerprint", "content_fingerprint"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    organization: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    job_type: Mapped[str | None] = mapped_column(String(60))
    employment_type: Mapped[str | None] = mapped_column(String(60))
    location: Mapped[str | None] = mapped_column(String(300))
    workplace_type: Mapped[str | None] = mapped_column(String(30))
    required_skills: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    preferred_skills: Mapped[list] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    experience_requirements: Mapped[dict | None] = mapped_column(JSON)
    education_requirements: Mapped[dict | None] = mapped_column(JSON)
    salary_min: Mapped[float | None] = mapped_column(Numeric(14, 2))
    salary_max: Mapped[float | None] = mapped_column(Numeric(14, 2))
    application_url: Mapped[str | None] = mapped_column(String(2000))
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("job_sources.id", ondelete="RESTRICT"), nullable=False)
    external_job_id: Mapped[str] = mapped_column(String(500), nullable=False)
    source_url: Mapped[str] = mapped_column(String(2000), nullable=False)
    publication_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    application_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="open", server_default="open")
    category: Mapped[str] = mapped_column(String(30), nullable=False)
    content_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    source_metadata: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    source: Mapped[JobSource] = relationship(back_populates="jobs")
    government_details: Mapped["GovernmentRecruitment | None"] = relationship(back_populates="job", cascade="all, delete-orphan", uselist=False)
    history: Mapped[list["JobHistory"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class GovernmentRecruitment(Base):
    __tablename__ = "government_recruitments"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True)
    recruiting_body: Mapped[str | None] = mapped_column(String(300))
    examination_name: Mapped[str | None] = mapped_column(String(300))
    advertisement_number: Mapped[str | None] = mapped_column(String(160))
    vacancy_count: Mapped[int | None] = mapped_column(Integer)
    age_limit: Mapped[dict | None] = mapped_column(JSON)
    category_relaxations: Mapped[dict | None] = mapped_column(JSON)
    qualification_requirements: Mapped[list | None] = mapped_column(JSON)
    application_start_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    application_deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    official_notification_url: Mapped[str | None] = mapped_column(String(2000))
    official_document_url: Mapped[str | None] = mapped_column(String(2000))
    examination_dates: Mapped[list | None] = mapped_column(JSON)
    selection_process: Mapped[list | None] = mapped_column(JSON)
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict, server_default="{}")
    review_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    job: Mapped[Job] = relationship(back_populates="government_details")


class JobHistory(Base):
    __tablename__ = "job_history"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    content_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot: Mapped[dict] = mapped_column(JSON, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    job: Mapped[Job] = relationship(back_populates="history")


class DiscoveryRun(Base):
    __tablename__ = "discovery_runs"
    __table_args__ = (Index("ix_discovery_runs_source_started", "source_id", "started_at"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("job_sources.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", server_default="queued")
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, default="scheduled", server_default="scheduled")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discovered_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    updated_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    error_message: Mapped[str | None] = mapped_column(String(500))
    source: Mapped[JobSource] = relationship(back_populates="runs")
