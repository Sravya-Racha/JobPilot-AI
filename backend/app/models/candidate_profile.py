import uuid
from datetime import date, datetime
from sqlalchemy import Date, DateTime, ForeignKey, Integer, JSON, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base


class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"
    __table_args__ = (UniqueConstraint("user_id", name="uq_candidate_profiles_user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    degree: Mapped[str | None] = mapped_column(String(120))
    branch: Mapped[str | None] = mapped_column(String(120))
    university: Mapped[str | None] = mapped_column(String(200))
    graduation_year: Mapped[int | None] = mapped_column(Integer)
    cgpa: Mapped[str | None] = mapped_column(String(20))
    summary: Mapped[str | None] = mapped_column(Text)
    location: Mapped[str | None] = mapped_column(String(300))
    skills: Mapped[list[str] | None] = mapped_column(JSON)
    projects: Mapped[list[str] | None] = mapped_column(JSON)
    internships: Mapped[list[str] | None] = mapped_column(JSON)
    work_experience: Mapped[list[str] | None] = mapped_column(JSON)
    certifications: Mapped[list[str] | None] = mapped_column(JSON)
    preferred_job_types: Mapped[list[str] | None] = mapped_column(JSON)
    preferred_locations: Mapped[list[str] | None] = mapped_column(JSON)
    salary_expectation_min: Mapped[float | None] = mapped_column(Numeric(14, 2))
    salary_expectation_max: Mapped[float | None] = mapped_column(Numeric(14, 2))
    experience_years: Mapped[float | None] = mapped_column(Numeric(5, 2))
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    nationality: Mapped[str | None] = mapped_column(String(100))
    category: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
