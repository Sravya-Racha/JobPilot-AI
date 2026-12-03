import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from celery.exceptions import CeleryError

from app.api.dependencies.auth import require_active_user, require_role
from app.db.session import get_db
from app.models.job import DiscoveryRun, GovernmentRecruitment, Job, JobSource
from app.schemas.job import DiscoveryRunRead, GovernmentRecruitmentRead, JobDetailRead, JobPage, JobRead, JobSourceCreate, JobSourceRead
from app.workers.discovery_tasks import discover_source

router = APIRouter(prefix="/jobs", tags=["job-discovery"])
admin_role = require_role("admin")


@router.get("", response_model=JobPage)
async def list_jobs(
    category: str | None = Query(default=None, pattern="^(technology|government)$"),
    location: str | None = Query(default=None, max_length=300),
    employment_type: str | None = Query(default=None, max_length=60),
    q: str | None = Query(default=None, max_length=200),
    skill: str | None = Query(default=None, max_length=80),
    page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db), _user=Depends(require_active_user),
) -> JobPage:
    query = select(Job)
    filters = []
    if category: filters.append(Job.category == category)
    if location: filters.append(Job.location.ilike(f"%{location}%"))
    if employment_type: filters.append(Job.employment_type.ilike(f"%{employment_type}%"))
    if q: filters.append(or_(Job.title.ilike(f"%{q}%"), Job.organization.ilike(f"%{q}%"), Job.description.ilike(f"%{q}%")))
    if skill: filters.append(or_(Job.required_skills.cast(str).ilike(f"%{skill}%"), Job.preferred_skills.cast(str).ilike(f"%{skill}%")))
    try:
        count = int((await db.execute(select(func.count()).select_from(Job).where(*filters))).scalar_one())
        rows = (await db.execute(query.where(*filters).options(selectinload(Job.government_details)).order_by(Job.discovered_at.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
        items = [JobDetailRead.model_validate(row) for row in rows]
        return JobPage(items=items, page=page, page_size=page_size, total=count)
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Job discovery data is temporarily unavailable") from exc


@router.get("/sources", response_model=list[JobSourceRead])
async def list_sources(db: AsyncSession = Depends(get_db), _user=Depends(require_active_user)):
    try:
        return list((await db.execute(select(JobSource).order_by(JobSource.category, JobSource.name))).scalars().all())
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Discovery sources are temporarily unavailable") from exc


@router.post("/sources", response_model=JobSourceRead, status_code=status.HTTP_201_CREATED)
async def create_source(payload: JobSourceCreate, db: AsyncSession = Depends(get_db), _admin=Depends(admin_role)):
    if (payload.source_type == "government_json") != (payload.category == "government"):
        raise HTTPException(status_code=422, detail="Government JSON feeds must use the government category; other adapters use technology")
    source = JobSource(**payload.model_dump(mode="json"))
    try:
        db.add(source)
        await db.commit()
        await db.refresh(source)
        return source
    except SQLAlchemyError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Source could not be saved; its name may already exist") from exc


@router.post("/sources/{source_id}/discover", status_code=status.HTTP_202_ACCEPTED)
async def trigger_discovery(source_id: uuid.UUID, db: AsyncSession = Depends(get_db), _admin=Depends(admin_role)):
    source = await db.get(JobSource, source_id)
    if source is None: raise HTTPException(status_code=404, detail="Discovery source not found")
    if not source.enabled: raise HTTPException(status_code=409, detail="Discovery source is disabled")
    try:
        task = discover_source.delay(str(source.id))
    except CeleryError as exc:
        raise HTTPException(status_code=503, detail="Discovery queue is temporarily unavailable") from exc
    return {"task_id": task.id, "status": "queued", "source_id": str(source.id)}


@router.get("/runs", response_model=list[DiscoveryRunRead])
async def list_runs(source_id: uuid.UUID | None = None, limit: int = Query(default=50, ge=1, le=200), db: AsyncSession = Depends(get_db), _admin=Depends(admin_role)):
    query = select(DiscoveryRun).order_by(DiscoveryRun.started_at.desc()).limit(limit)
    if source_id: query = query.where(DiscoveryRun.source_id == source_id)
    try: return list((await db.execute(query)).scalars().all())
    except SQLAlchemyError as exc: raise HTTPException(status_code=503, detail="Discovery history is temporarily unavailable") from exc


@router.get("/discovery/overview")
async def discovery_overview(db: AsyncSession = Depends(get_db), _user=Depends(require_active_user)):
    """Return persisted discovery metrics for the candidate dashboard; never invent sample counts."""
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    closing_window = now + timedelta(days=14)
    try:
        async def count_jobs(*conditions):
            return int((await db.execute(
                select(func.count()).select_from(Job).where(*conditions)
            )).scalar_one())

        totals = {
            "all": await count_jobs(),
            "technology": await count_jobs(Job.category == "technology", Job.status == "open"),
            "government": await count_jobs(Job.category == "government", Job.status == "open"),
            "closing_soon": await count_jobs(
                Job.status == "open",
                Job.application_deadline.is_not(None),
                Job.application_deadline >= now,
                Job.application_deadline <= closing_window,
            ),
        }
        source_total = int((await db.execute(
            select(func.count()).select_from(JobSource)
        )).scalar_one())
        source_enabled = int((await db.execute(
            select(func.count()).select_from(JobSource).where(JobSource.enabled.is_(True))
        )).scalar_one())
        source_failed = int((await db.execute(
            select(func.count()).select_from(JobSource).where(
                JobSource.enabled.is_(True), JobSource.last_error.is_not(None)
            )
        )).scalar_one())
        recent_jobs = (await db.execute(
            select(Job).options(selectinload(Job.government_details))
            .where(Job.status == "open")
            .order_by(Job.discovered_at.desc()).limit(8)
        )).scalars().all()
        recent_runs = (await db.execute(
            select(DiscoveryRun).order_by(DiscoveryRun.started_at.desc()).limit(5)
        )).scalars().all()
        last_success = (await db.execute(
            select(func.max(JobSource.last_successful_discovery))
        )).scalar_one()
        return {
            "totals": totals,
            "sources": {
                "total": source_total,
                "enabled": source_enabled,
                "failed": source_failed,
                "awaiting_configuration": max(source_total - source_enabled, 0),
            },
            "last_successful_discovery": last_success,
            "recent_jobs": [JobDetailRead.model_validate(item).model_dump(mode="json") for item in recent_jobs],
            "recent_runs": [DiscoveryRunRead.model_validate(item).model_dump(mode="json") for item in recent_runs],
            "discovery_configured": source_enabled > 0,
        }
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Discovery overview is temporarily unavailable") from exc


@router.get("/{job_id}", response_model=JobDetailRead)
async def get_job(job_id: uuid.UUID, db: AsyncSession = Depends(get_db), _user=Depends(require_active_user)):
    try:
        job = (await db.execute(select(Job).where(Job.id == job_id).options(selectinload(Job.government_details)))).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Job data is temporarily unavailable") from exc
    if job is None: raise HTTPException(status_code=404, detail="Job not found")
    return job
