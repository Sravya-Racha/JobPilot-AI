import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class CandidateProfileCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
    degree: str | None = Field(default=None, max_length=120)
    branch: str | None = Field(default=None, max_length=120)
    university: str | None = Field(default=None, max_length=200)
    graduation_year: int | None = Field(default=None, ge=1950, le=2100)
    cgpa: str | None = Field(default=None, max_length=20)
    summary: str | None = None


class CandidateProfileRead(CandidateProfileCreate):
    id: uuid.UUID
    created_at: datetime
    updated_at: datetime
    model_config = ConfigDict(from_attributes=True)
