import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.api.dependencies.auth import require_active_user
from app.db.session import get_db
from app.models.candidate_profile import CandidateProfile
from app.models.job import Job
from app.models.match import CandidateJobMatch
from app.models.user import User
from app.schemas.matching import (
    MatchEvaluationRequest, MatchEvaluationResult, MatchFeedbackRequest, MatchPage,
    MatchRead, MatchSummary,
)
from app.services.match_persistence import build_match_response, evaluate_candidate_job

router = APIRouter(prefix="/matches", tags=["eligibility-and-matching"])


def _ensure_candidate_scope(user: User, candidate_id: uuid.UUID | None) -> uuid.UUID | None:
    if user.role != "admin" and candidate_id is not None and candidate_id != user.id:
        raise HTTPException(status_code=403, detail="Candidates may access only their own matches")
    if user.role == "admin":
        return candidate_id
    return user.id


def _base_query(candidate_id: uuid.UUID | None, user: User):
    query = select(CandidateJobMatch).join(Job, Job.id == CandidateJobMatch.job_id)
    if user.role != "admin":
        query = query.where(CandidateJobMatch.user_id == user.id)
    elif candidate_id is not None:
        query = query.where(CandidateJobMatch.user_id == candidate_id)
    return query


@router.get("", response_model=MatchPage)
async def list_matches(
    candidate_id: uuid.UUID | None = None,
    eligibility: str | None = Query(default=None, pattern="^(ELIGIBLE|INELIGIBLE|NEEDS_REVIEW)$"),
    category: str | None = Query(default=None, pattern="^(technology|government)$"),
    location: str | None = Query(default=None, max_length=300),
    minimum_score: float | None = Query(default=None, ge=0, le=100),
    review_status: str | None = Query(default=None, pattern="^(new|reviewed|interested|not_interested)$"),
    sort: str = Query(default="score", pattern="^(score|newest|deadline)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user),
) -> MatchPage:
    candidate_id = _ensure_candidate_scope(user, candidate_id)
    query = _base_query(candidate_id, user)
    if eligibility: query = query.where(CandidateJobMatch.eligibility_status == eligibility)
    if category: query = query.where(Job.category == category)
    if location: query = query.where(Job.location.ilike(f"%{location}%"))
    if minimum_score is not None: query = query.where(CandidateJobMatch.match_score >= minimum_score)
    if review_status: query = query.where(CandidateJobMatch.candidate_review_status == review_status)
    count_query = select(func.count()).select_from(query.subquery())
    if sort == "score": query = query.order_by(CandidateJobMatch.match_score.desc().nullslast(), CandidateJobMatch.evaluated_at.desc())
    elif sort == "deadline": query = query.order_by(Job.application_deadline.asc().nullslast(), CandidateJobMatch.match_score.desc().nullslast())
    else: query = query.order_by(CandidateJobMatch.evaluated_at.desc())
    try:
        total = int((await db.execute(count_query)).scalar_one())
        rows = list((await db.execute(query.offset((page - 1) * page_size).limit(page_size))).scalars().all())
        items = [MatchRead.model_validate(await build_match_response(db, row)) for row in rows]
        return MatchPage(items=items, page=page, page_size=page_size, total=total)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Match data is temporarily unavailable") from exc


@router.get("/summary", response_model=MatchSummary)
async def match_summary(
    candidate_id: uuid.UUID | None = None,
    db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user),
) -> MatchSummary:
    candidate_id = _ensure_candidate_scope(user, candidate_id)
    scoped = _base_query(candidate_id, user).subquery()
    try:
        result = await db.execute(select(
            func.count().label("total"),
            func.count().filter(scoped.c.eligibility_status == "ELIGIBLE").label("eligible"),
            func.count().filter(scoped.c.eligibility_status == "INELIGIBLE").label("ineligible"),
            func.count().filter(scoped.c.eligibility_status == "NEEDS_REVIEW").label("needs_review"),
            func.avg(scoped.c.match_score).label("average_score"),
        ))
        row = result.one()
        return MatchSummary(total=row.total, eligible=row.eligible, ineligible=row.ineligible,
                            needs_review=row.needs_review, average_score=round(float(row.average_score), 2) if row.average_score is not None else None)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Match summary is temporarily unavailable") from exc


@router.post("/evaluate", response_model=MatchEvaluationResult, status_code=status.HTTP_200_OK)
async def evaluate_matches(
    payload: MatchEvaluationRequest,
    db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user),
) -> MatchEvaluationResult:
    candidate_id = _ensure_candidate_scope(user, payload.candidate_id)
    if candidate_id is None:
        raise HTTPException(status_code=422, detail="Administrators must provide candidate_id")
    profile = await db.scalar(select(CandidateProfile.id).where(CandidateProfile.user_id == candidate_id))
    if profile is None:
        raise HTTPException(status_code=409, detail="Create a candidate profile before evaluating matches")
    if payload.job_id:
        job_ids = [payload.job_id]
        if await db.scalar(select(Job.id).where(Job.id == payload.job_id)) is None:
            raise HTTPException(status_code=404, detail="Job not found")
    else:
        job_ids = list((await db.execute(select(Job.id).order_by(Job.discovered_at.desc()).limit(payload.max_jobs))).scalars().all())
    changed = 0
    try:
        for job_id in job_ids:
            _, did_evaluate = await evaluate_candidate_job(db, candidate_id, job_id)
            changed += int(did_evaluate)
        await db.commit()
        return MatchEvaluationResult(evaluated_count=changed, skipped_count=len(job_ids) - changed, total_requested=len(job_ids))
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(status_code=503, detail="Matching evaluation is temporarily unavailable") from exc


@router.get("/{match_id}", response_model=MatchRead)
async def get_match(
    match_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user),
) -> MatchRead:
    try:
        query = select(CandidateJobMatch).where(CandidateJobMatch.id == match_id)
        if user.role != "admin": query = query.where(CandidateJobMatch.user_id == user.id)
        match = (await db.execute(query)).scalar_one_or_none()
        if match is None: raise HTTPException(status_code=404, detail="Match not found")
        return MatchRead.model_validate(await build_match_response(db, match))
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Match data is temporarily unavailable") from exc


@router.post("/{match_id}/feedback", response_model=MatchRead)
async def update_match_feedback(
    match_id: uuid.UUID, payload: MatchFeedbackRequest,
    db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user),
) -> MatchRead:
    try:
        query = select(CandidateJobMatch).where(CandidateJobMatch.id == match_id)
        if user.role != "admin": query = query.where(CandidateJobMatch.user_id == user.id)
        match = (await db.execute(query)).scalar_one_or_none()
        if match is None: raise HTTPException(status_code=404, detail="Match not found")
        match.candidate_review_status = payload.status
        await db.commit()
        await db.refresh(match)
        return MatchRead.model_validate(await build_match_response(db, match))
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(status_code=503, detail="Match feedback could not be saved") from exc
