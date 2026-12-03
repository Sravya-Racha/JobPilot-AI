import uuid
import logging

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import require_active_user, require_role
from app.db.session import get_db
from app.models.candidate_profile import CandidateProfile
from app.models.user import User
from app.schemas.profile import (
    CandidateProfileCreate,
    CandidateProfileRead,
    CandidateProfileUpdate,
)

router = APIRouter(prefix="/profiles", tags=["candidate-profiles"])
candidate_role = require_role("candidate")
logger = logging.getLogger(__name__)


def _queue_matching(user_id: uuid.UUID) -> None:
    try:
        from app.workers.matching_tasks import evaluate_candidate_matches
        evaluate_candidate_matches.delay(str(user_id))
    except Exception:
        logger.exception("Candidate profile saved but job matching could not be queued")


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Profile storage is temporarily unavailable",
    )


async def _get_profile(db: AsyncSession, profile_id: uuid.UUID) -> CandidateProfile:
    result = await db.execute(
        select(CandidateProfile).where(CandidateProfile.id == profile_id)
    )
    profile = result.scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=404, detail="Candidate profile not found")
    return profile


def _ensure_profile_access(profile: CandidateProfile, user: User) -> None:
    if user.role != "admin" and profile.user_id != user.id:
        raise HTTPException(status_code=404, detail="Candidate profile not found")


@router.post("", response_model=CandidateProfileRead, status_code=status.HTTP_201_CREATED)
async def create_profile(
    payload: CandidateProfileCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(candidate_role),
) -> CandidateProfile:
    profile = CandidateProfile(**payload.model_dump(), user_id=user.id)
    try:
        db.add(profile)
        await db.commit()
        await db.refresh(profile)
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="A profile already exists for this account") from exc
    except SQLAlchemyError as exc:
        await db.rollback()
        raise _database_unavailable() from exc
    _queue_matching(user.id)
    return profile


@router.get("", response_model=list[CandidateProfileRead])
async def list_profiles(
    db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)
) -> list[CandidateProfile]:
    try:
        query = select(CandidateProfile)
        if user.role != "admin":
            query = query.where(CandidateProfile.user_id == user.id)
        result = await db.execute(query.order_by(CandidateProfile.created_at.desc()))
        return list(result.scalars().all())
    except SQLAlchemyError as exc:
        raise _database_unavailable() from exc


@router.get("/{profile_id}", response_model=CandidateProfileRead)
async def get_profile(
    profile_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
) -> CandidateProfile:
    try:
        profile = await _get_profile(db, profile_id)
        _ensure_profile_access(profile, user)
        return profile
    except SQLAlchemyError as exc:
        raise _database_unavailable() from exc


@router.put("/{profile_id}", response_model=CandidateProfileRead)
async def update_profile(
    profile_id: uuid.UUID,
    payload: CandidateProfileUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
) -> CandidateProfile:
    try:
        profile = await _get_profile(db, profile_id)
        _ensure_profile_access(profile, user)
        for field, value in payload.model_dump().items():
            setattr(profile, field, value)
        await db.commit()
        await db.refresh(profile)
        _queue_matching(user.id)
        return profile
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        await db.rollback()
        raise _database_unavailable() from exc


@router.delete("/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_profile(
    profile_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_active_user),
) -> Response:
    try:
        profile = await _get_profile(db, profile_id)
        _ensure_profile_access(profile, user)
        await db.delete(profile)
        await db.commit()
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        await db.rollback()
        raise _database_unavailable() from exc
