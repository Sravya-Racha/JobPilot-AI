import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from celery import shared_task
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from app.core.config import settings
from app.models.application import ApplicationEvent, ApplicationReminder, JobApplication
from app.models.job import GovernmentRecruitment, Job
from app.models.match import CandidateJobMatch
from app.models.notification import Notification, NotificationDelivery, NotificationPreference
from app.models.user import User
from app.services.notification_providers import DevelopmentEmailProvider, WhatsAppCloudProvider, email_provider
from app.services.notifications import create_notification

logger = logging.getLogger(__name__)

def quiet_now(now: datetime, prefs: NotificationPreference) -> bool:
    if prefs.quiet_hours_start is None or prefs.quiet_hours_end is None:
        return False
    try: local = now.astimezone(ZoneInfo(prefs.timezone))
    except ZoneInfoNotFoundError: local = now.astimezone(ZoneInfo("UTC"))
    current = local.timetz().replace(tzinfo=None)
    start, end = prefs.quiet_hours_start, prefs.quiet_hours_end
    return start <= current < end if start < end else (current >= start or current < end)

@shared_task(name="app.workers.notification_tasks.dispatch_pending_notifications", autoretry_for=(Exception,), retry_backoff=True, retry_jitter=True, max_retries=3)
def dispatch_pending_notifications(delivery_ids: list[str] | None = None):
    parsed_ids = [uuid.UUID(value) for value in delivery_ids] if delivery_ids else None
    return asyncio.run(_dispatch_pending(parsed_ids))

@shared_task(name="app.workers.notification_tasks.generate_due_notifications", autoretry_for=(Exception,), retry_backoff=True, retry_jitter=True, max_retries=3)
def generate_due_notifications():
    return asyncio.run(_generate_due_notifications())

@shared_task(name="app.workers.notification_tasks.cleanup_expired_notifications", autoretry_for=(Exception,), retry_backoff=True, retry_jitter=True, max_retries=3)
def cleanup_expired_notifications():
    return asyncio.run(_cleanup_expired())

async def _dispatch_pending(delivery_ids=None):
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    counts = {"sent": 0, "skipped": 0, "retrying": 0, "failed": 0}
    now = datetime.now(timezone.utc)
    try:
        async with Session() as db:
            stale = (await db.execute(select(NotificationDelivery).where(
                NotificationDelivery.delivery_status == "sending",
                NotificationDelivery.attempt_started_at <= now - timedelta(minutes=15),
            ).with_for_update(skip_locked=True).limit(100))).scalars().all()
            for delivery in stale:
                delivery.retry_count += 1
                delivery.last_error = "Previous dispatch worker did not complete"
                if delivery.retry_count >= 6:
                    delivery.delivery_status = "failed"
                else:
                    delivery.delivery_status = "queued"
                    delivery.next_attempt_at = now + timedelta(seconds=min(60 * (2 ** min(delivery.retry_count, 6)), 3600))
            await db.commit()
            query = select(NotificationDelivery.id).where(
                NotificationDelivery.delivery_status == "queued",
                (NotificationDelivery.next_attempt_at.is_(None) | (NotificationDelivery.next_attempt_at <= now)),
            ).order_by(NotificationDelivery.created_at).limit(100)
            if delivery_ids is not None: query = query.where(NotificationDelivery.id.in_(delivery_ids))
            rows = (await db.execute(query)).scalars().all()
        for delivery_id in rows:
            result = await _deliver_one(Session, delivery_id, now)
            counts[result] += 1
        return counts
    finally:
        await engine.dispose()

async def _deliver_one(Session, delivery_id, now):
    async with Session() as db:
        row = (await db.execute(select(NotificationDelivery, Notification, User, NotificationPreference)
            .join(Notification, Notification.id == NotificationDelivery.notification_id)
            .join(User, User.id == Notification.user_id)
            .join(NotificationPreference, NotificationPreference.user_id == User.id)
            .where(NotificationDelivery.id == delivery_id, NotificationDelivery.delivery_status == "queued")
            .with_for_update(of=NotificationDelivery, skip_locked=True))).one_or_none()
        if row is None: return "skipped"
        delivery, notification, user, prefs = row
        if notification.expires_at and notification.expires_at <= now:
            delivery.delivery_status = "skipped"; delivery.last_error = "Notification expired before dispatch"
            await db.commit(); return "skipped"
        if (prefs.category_preferences or {}).get(notification.notification_type, True) is False:
            delivery.delivery_status = "skipped"; delivery.last_error = "Notification category is disabled in user preferences"
            await db.commit(); return "skipped"
        if delivery.channel == "email" and not prefs.email_enabled:
            delivery.delivery_status = "skipped"; delivery.last_error = "Email delivery is disabled in user preferences"
            await db.commit(); return "skipped"
        if delivery.channel != "email" and delivery.channel != "whatsapp":
            delivery.delivery_status = "skipped"; delivery.last_error = "Unsupported outbound channel"
            await db.commit(); return "skipped"
        if delivery.channel == "whatsapp" and (not prefs.whatsapp_opted_in or not prefs.whatsapp_enabled or not prefs.whatsapp_phone):
            delivery.delivery_status = "skipped"; delivery.last_error = "WhatsApp consent is not active"
            await db.commit(); return "skipped"
        if delivery.channel == "whatsapp" and not WhatsAppCloudProvider().enabled:
            delivery.delivery_status = "skipped"; delivery.last_error = "WhatsApp Cloud API is disabled or not configured"
            await db.commit(); return "skipped"
        if notification.priority not in {"urgent"} and quiet_now(now, prefs):
            return "skipped"
        delivery.delivery_status = "sending"
        delivery.attempt_started_at = now
        await db.commit()
        channel = delivery.channel
        recipient = user.email if channel == "email" else prefs.whatsapp_phone
        title, message = notification.title, notification.message
        delivery_id_copy = delivery.id
    try:
        if channel == "email":
            provider = email_provider()
            reference = provider.send(recipient, title, message)
            development_only = isinstance(provider, DevelopmentEmailProvider)
        else:
            reference = await WhatsAppCloudProvider().send_template(recipient, title, message)
            development_only = False
        async with Session() as db:
            delivery = await db.get(NotificationDelivery, delivery_id_copy)
            if delivery:
                delivery.provider_reference = reference
                delivery.delivery_status = "skipped" if development_only else "sent"
                delivery.sent_at = None if development_only else datetime.now(timezone.utc)
                delivery.last_error = "Development logging only; no email was sent" if development_only else None
                delivery.next_attempt_at = None
                await db.commit()
        return "skipped" if development_only else "sent"
    except Exception as exc:
        logger.warning("Notification provider failed for channel %s (%s)", channel, type(exc).__name__)
        async with Session() as db:
            delivery = await db.get(NotificationDelivery, delivery_id_copy)
            if delivery:
                delivery.retry_count += 1
                delivery.last_error = f"Provider delivery failed ({type(exc).__name__})"[:300]
                delivery.delivery_status = "failed" if delivery.retry_count >= 6 else "queued"
                if delivery.delivery_status == "queued":
                    delay = min(60 * (2 ** min(delivery.retry_count, 6)), 3600)
                    delivery.next_attempt_at = datetime.now(timezone.utc) + timedelta(seconds=delay)
                await db.commit()
        return "failed" if delivery and delivery.delivery_status == "failed" else "retrying"

async def _generate_due_notifications():
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)
    created = 0
    try:
        async with Session() as db:
            due = (await db.execute(select(ApplicationReminder, JobApplication, Job)
                .join(JobApplication, JobApplication.id == ApplicationReminder.application_id)
                .join(Job, Job.id == JobApplication.job_id)
                .where(ApplicationReminder.scheduled_for <= now, JobApplication.deleted_at.is_(None),
                       JobApplication.status.not_in(["SUBMITTED", "WITHDRAWN", "REJECTED", "EXPIRED"]))
                .limit(500))).all()
            for reminder, application, job in due:
                notification = await create_notification(db, user_id=reminder.user_id, category="application_deadline",
                    title=f"Application deadline: {job.title}", message=f"The application deadline for {job.title} at {job.organization} is approaching.",
                    dedupe_key=f"application-reminder:{reminder.id}", entity_type="application", entity_id=application.id, priority="high")
                created += notification is not None
            # Government recruitment deadlines and examination dates are tied to matched candidates.
            jobs = (await db.execute(select(Job, GovernmentRecruitment).join(GovernmentRecruitment, GovernmentRecruitment.job_id == Job.id)
                .where((Job.application_deadline.is_not(None) & (Job.application_deadline > now) & (Job.application_deadline <= now + timedelta(days=7))) |
                       (GovernmentRecruitment.application_deadline.is_not(None) & (GovernmentRecruitment.application_deadline > now) & (GovernmentRecruitment.application_deadline <= now + timedelta(days=7))))
                .limit(500))).all()
            for job, details in jobs:
                deadline = details.application_deadline or job.application_deadline
                matches = (await db.execute(select(CandidateJobMatch.user_id).where(CandidateJobMatch.job_id == job.id))).scalars().all()
                for user_id in set(matches):
                    notification = await create_notification(db, user_id=user_id, category="recruitment_deadline",
                        title=f"Recruitment deadline: {job.title}", message=f"The application deadline for {job.title} is {deadline.astimezone(timezone.utc).date().isoformat()}.",
                        dedupe_key=f"government-deadline:{job.id}:{deadline.isoformat()}", entity_type="job", entity_id=job.id, priority="high")
                    created += notification is not None
                dates = details.examination_dates if isinstance(details.examination_dates, list) else []
                for index, item in enumerate(dates):
                    date_value = item.get("date") if isinstance(item, dict) else item
                    try: assessment_date = datetime.fromisoformat(str(date_value).replace("Z", "+00:00"))
                    except (ValueError, TypeError): continue
                    if assessment_date.tzinfo is None: assessment_date = assessment_date.replace(tzinfo=timezone.utc)
                    if now < assessment_date <= now + timedelta(days=7):
                        for user_id in set(matches):
                            notification = await create_notification(db, user_id=user_id, category="assessment_reminder",
                                title=f"Assessment date: {job.title}", message=f"A published examination or assessment date is {assessment_date.astimezone(timezone.utc).date().isoformat()}.",
                                dedupe_key=f"assessment:{job.id}:{index}:{assessment_date.isoformat()}", entity_type="job", entity_id=job.id, priority="high")
                            created += notification is not None
            events = (await db.execute(select(ApplicationEvent, JobApplication)
                .join(JobApplication, JobApplication.id == ApplicationEvent.application_id)
                .where(ApplicationEvent.new_status.in_(["ASSESSMENT", "INTERVIEW"]), JobApplication.deleted_at.is_(None))
                .order_by(ApplicationEvent.created_at.desc()).limit(1000))).all()
            for event, application in events:
                scheduled_value = (event.evidence or {}).get("scheduled_at") if isinstance(event.evidence, dict) else None
                try: scheduled = datetime.fromisoformat(str(scheduled_value).replace("Z", "+00:00"))
                except (ValueError, TypeError): continue
                if scheduled.tzinfo is None: scheduled = scheduled.replace(tzinfo=timezone.utc)
                if not now < scheduled <= now + timedelta(days=7): continue
                category = "interview_reminder" if event.new_status == "INTERVIEW" else "assessment_reminder"
                notification = await create_notification(db, user_id=application.user_id, category=category,
                    title=f"{event.new_status.title()} scheduled", message=f"Your application schedule is {scheduled.astimezone(timezone.utc).date().isoformat()}.",
                    dedupe_key=f"application-schedule:{event.id}", entity_type="application", entity_id=application.id, priority="high")
                created += notification is not None
            await db.commit()
            return {"created_count": created}
    finally: await engine.dispose()

async def _cleanup_expired():
    engine = create_async_engine(settings.DATABASE_URL, pool_pre_ping=True)
    Session = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with Session() as db:
            result = await db.execute(delete(Notification).where(Notification.expires_at.is_not(None), Notification.expires_at <= datetime.now(timezone.utc)))
            await db.commit()
            return {"deleted_count": result.rowcount or 0}
    finally: await engine.dispose()
