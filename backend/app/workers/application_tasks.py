import asyncio
from datetime import datetime, timedelta, timezone
from celery import shared_task
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from app.core.config import settings
from app.models.application import ApplicationEvent, ApplicationReminder, JobApplication
from app.models.job import Job
from app.services.notifications import create_notification

@shared_task(name="app.workers.application_tasks.monitor_application_deadlines", bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_jitter=True, max_retries=3)
def monitor_application_deadlines(self):
    return asyncio.run(_monitor())

@shared_task(name="app.workers.application_tasks.generate_application_reminders", bind=True, autoretry_for=(Exception,), retry_backoff=True, retry_jitter=True, max_retries=3)
def generate_application_reminders(self):
    return asyncio.run(_generate_reminders())

async def _monitor():
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    try:
        async with Session() as db:
            rows = (await db.execute(select(JobApplication, Job).join(Job, Job.id == JobApplication.job_id).where(
                JobApplication.deleted_at.is_(None), JobApplication.status.in_(["SAVED", "DRAFT", "PENDING_REVIEW", "APPROVED"]),
                Job.application_deadline.is_not(None), Job.application_deadline <= now).with_for_update())).all()
            for app, job in rows:
                old = app.status; app.status = "EXPIRED"; app.updated_at = now
                db.add(ApplicationEvent(application_id=app.id, event_type="deadline_expired", previous_status=old,
                    new_status="EXPIRED", description="Application deadline passed before submission was confirmed.",
                    evidence={"deadline": job.application_deadline.isoformat(), "submission_confirmed": False}))
                await create_notification(db, user_id=app.user_id, category="application_update",
                    title=f"Application expired: {job.title}", message=f"The application window for {job.title} has closed.",
                    dedupe_key=f"application-expired:{app.id}:{job.application_deadline.isoformat()}",
                    entity_type="application", entity_id=app.id, priority="high")
            await db.commit()
            return {"expired_count": len(rows)}
    finally:
        await engine.dispose()

async def _generate_reminders():
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    created = 0
    try:
        async with Session() as db:
            rows = (await db.execute(select(JobApplication, Job).join(Job, Job.id == JobApplication.job_id).where(
                JobApplication.deleted_at.is_(None), JobApplication.status.in_(["SAVED", "DRAFT", "PENDING_REVIEW", "APPROVED"]),
                Job.application_deadline.is_not(None), Job.application_deadline > now))).all()
            for app, job in rows:
                for kind, offset in (("deadline_7d", 7), ("deadline_1d", 1)):
                    scheduled = job.application_deadline - timedelta(days=offset)
                    existing = await db.scalar(select(ApplicationReminder.id).where(
                        ApplicationReminder.application_id == app.id, ApplicationReminder.reminder_type == kind))
                    if existing is None:
                        db.add(ApplicationReminder(application_id=app.id, user_id=app.user_id,
                            reminder_type=kind, scheduled_for=max(scheduled, now)))
                        created += 1
            await db.commit()
            return {"generated_count": created}
    finally:
        await engine.dispose()
