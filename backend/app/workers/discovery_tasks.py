import asyncio
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.models.job import Job, JobSource
from app.services.job_discovery import run_discovery
from app.workers.celery_app import celery_app
from app.workers.matching_tasks import evaluate_jobs_batch

logger = logging.getLogger(__name__)


async def _run(source_id: str | None = None, category: str | None = None):
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True, poolclass=NullPool)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    outcomes = []
    try:
        async with sessions() as db:
            query = select(JobSource).where(JobSource.enabled.is_(True))
            if source_id:
                query = query.where(JobSource.id == UUID(source_id))
            if category:
                query = query.where(JobSource.category == category)
            ids = [str(item.id) for item in (await db.execute(query)).scalars().all()]
        for item in ids:
            async with sessions() as db:
                run = await run_discovery(db, UUID(item), "scheduled" if source_id is None else "manual")
                if run.status == "failed":
                    raise RuntimeError(f"Discovery failed for source {item}; see persisted run metadata")
                outcomes.append({"run_id": str(run.id), "status": run.status})
                affected = list((await db.execute(
                    select(Job.id).where(Job.source_id == UUID(item), Job.updated_at >= run.started_at).limit(500)
                )).scalars().all())
                if affected:
                    try:
                        evaluate_jobs_batch.delay([str(job_id) for job_id in affected])
                    except Exception:
                        logger.exception("Discovered job matching could not be queued for source %s", item)
    finally:
        await engine.dispose()
    return outcomes


@celery_app.task(bind=True, name="app.workers.discovery_tasks.discover_source", max_retries=3)
def discover_source(self, source_id: str):
    try:
        return asyncio.run(_run(source_id=source_id))
    except Exception as exc:
        raise self.retry(exc=exc, countdown=min(10 * (2 ** (self.request.retries or 0)), 120))


@celery_app.task(bind=True, name="app.workers.discovery_tasks.discover_technology", max_retries=3)
def discover_technology(self):
    try:
        return asyncio.run(_run(category="technology"))
    except Exception as exc:
        raise self.retry(exc=exc, countdown=min(10 * (2 ** (self.request.retries or 0)), 120))


@celery_app.task(bind=True, name="app.workers.discovery_tasks.discover_government", max_retries=3)
def discover_government(self):
    try:
        return asyncio.run(_run(category="government"))
    except Exception as exc:
        raise self.retry(exc=exc, countdown=min(10 * (2 ** (self.request.retries or 0)), 120))
