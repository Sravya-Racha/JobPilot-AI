from celery import Celery
from app.core.config import settings

celery_app = Celery(
    "jobpilot",
    broker=settings.REDIS_URL.replace("/0", "/1"),
    backend=settings.REDIS_URL.replace("/0", "/2"),
    include=["app.workers.resume_tasks", "app.workers.discovery_tasks", "app.workers.matching_tasks", "app.workers.agent_tasks", "app.workers.application_tasks", "app.workers.notification_tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Kolkata",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "discover-technology-jobs": {"task": "app.workers.discovery_tasks.discover_technology", "schedule": settings.DISCOVERY_TECH_INTERVAL_SECONDS},
        "discover-government-jobs": {"task": "app.workers.discovery_tasks.discover_government", "schedule": settings.DISCOVERY_GOV_INTERVAL_SECONDS},
        "monitor-application-deadlines": {"task": "app.workers.application_tasks.monitor_application_deadlines", "schedule": 3600},
        "generate-application-reminders": {"task": "app.workers.application_tasks.generate_application_reminders", "schedule": 3600},
        "generate-due-notifications": {"task": "app.workers.notification_tasks.generate_due_notifications", "schedule": 3600},
        "dispatch-notification-outbox": {"task": "app.workers.notification_tasks.dispatch_pending_notifications", "schedule": settings.NOTIFICATION_DISPATCH_INTERVAL_SECONDS},
        "cleanup-expired-notifications": {"task": "app.workers.notification_tasks.cleanup_expired_notifications", "schedule": 86400},
    },
)
