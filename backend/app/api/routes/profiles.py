from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.candidate_profile import CandidateProfile
from app.schemas.profile import CandidateProfileCreate, CandidateProfileRead

router = APIRouter(prefix="/profile", tags=["candidate-profile"])


@router.post("", response_model=CandidateProfileRead, status_code=201)
async def create_profile(payload: CandidateProfileCreate, db: AsyncSession = Depends(get_db)):
    profile = CandidateProfile(**payload.model_dump())
    db.add(profile)
    await db.commit()
    await db.refresh(profile)
    return profile


@router.get("", response_model=list[CandidateProfileRead])
async def list_profiles(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(CandidateProfile).order_by(CandidateProfile.created_at.desc()))
    return list(result.scalars().all())


@router.get("/{profile_id}", response_model=CandidateProfileRead)
async def get_profile(profile_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(CandidateProfile).where(CandidateProfile.id == profile_id))
    profile = result.scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=404, detail="Candidate profile not found")
    return profile
