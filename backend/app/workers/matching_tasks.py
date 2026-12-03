import asyncio
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.models.candidate_profile import CandidateProfile
from app.models.job import Job
from app.services.match_persistence import evaluate_candidate_job
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


async def _evaluate_candidate(user_id: UUID, job_ids: list[UUID] | None = None, max_jobs: int = 500) -> dict[str, int]:
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    evaluated = 0
    try:
        async with sessions() as db:
            if await db.scalar(select(CandidateProfile.id).where(CandidateProfile.user_id == user_id)) is None:
                return {"evaluated": 0, "skipped": 0}
            query = select(Job.id).order_by(Job.discovered_at.desc()).limit(max_jobs)
            if job_ids is not None:
                query = select(Job.id).where(Job.id.in_(job_ids)).order_by(Job.discovered_at.desc())
            ids = list((await db.execute(query)).scalars().all())
            for index, job_id in enumerate(ids, start=1):
                _, changed = await evaluate_candidate_job(db, user_id, job_id)
                evaluated += int(changed)
                if index % 100 == 0:
                    await db.commit()
            await db.commit()
        return {"evaluated": evaluated, "skipped": len(ids) - evaluated}
    finally:
        await engine.dispose()


async def _evaluate_job(job_id: UUID) -> dict[str, int]:
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    evaluated = 0
    skipped = 0
    try:
        async with sessions() as db:
            if await db.scalar(select(Job.id).where(Job.id == job_id)) is None:
                return {"evaluated": 0, "skipped": 0}
            user_ids = list((await db.execute(select(CandidateProfile.user_id).where(CandidateProfile.user_id.is_not(None)))).scalars().all())
            for index, user_id in enumerate(user_ids, start=1):
                _, changed = await evaluate_candidate_job(db, user_id, job_id)
                evaluated += int(changed)
                skipped += int(not changed)
                if index % 100 == 0:
                    await db.commit()
            await db.commit()
        return {"evaluated": evaluated, "skipped": skipped}
    finally:
        await engine.dispose()


@celery_app.task(bind=True, name="app.workers.matching_tasks.evaluate_candidate_matches", max_retries=3)
def evaluate_candidate_matches(self, user_id: str, max_jobs: int = 500):
    try:
        return asyncio.run(_evaluate_candidate(UUID(user_id), max_jobs=max_jobs))
    except Exception as exc:
        raise self.retry(exc=exc, countdown=min(10 * (2 ** (self.request.retries or 0)), 120))


@celery_app.task(bind=True, name="app.workers.matching_tasks.evaluate_job_matches", max_retries=3)
def evaluate_job_matches(self, job_id: str):
    try:
        return asyncio.run(_evaluate_job(UUID(job_id)))
    except Exception as exc:
        raise self.retry(exc=exc, countdown=min(10 * (2 ** (self.request.retries or 0)), 120))


@celery_app.task(bind=True, name="app.workers.matching_tasks.evaluate_jobs_batch", max_retries=3)
def evaluate_jobs_batch(self, job_ids: list[str]):
    try:
        ids = [UUID(value) for value in job_ids[:500]]
        engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, poolclass=NullPool)
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        async def execute_batch():
            evaluated = skipped = 0
            try:
                async with sessions() as db:
                    user_ids = list((await db.execute(select(CandidateProfile.user_id).where(CandidateProfile.user_id.is_not(None)))).scalars().all())
                    for job_id in ids:
                        for user_id in user_ids:
                            _, changed = await evaluate_candidate_job(db, user_id, job_id)
                            evaluated += int(changed)
                            skipped += int(not changed)
                    await db.commit()
                return {"evaluated": evaluated, "skipped": skipped}
            finally:
                await engine.dispose()
        return asyncio.run(execute_batch())
    except Exception as exc:
        logger.exception("Batch job matching failed")
        raise self.retry(exc=exc, countdown=min(10 * (2 ** (self.request.retries or 0)), 120))
