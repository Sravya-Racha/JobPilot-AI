import uuid
from datetime import datetime, timedelta, timezone
from typing import Any
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.models.notification import Notification, NotificationDelivery, NotificationPreference
from app.models.user import User


async def create_notification(db: AsyncSession, *, user_id: uuid.UUID, category: str, title: str, message: str,
                              dedupe_key: str, entity_type: str | None = None, entity_id: uuid.UUID | None = None,
                              priority: str = "normal", expires_at: datetime | None = None) -> Notification | None:
    prefs = await db.get(NotificationPreference, user_id)
    if prefs is None:
        prefs = NotificationPreference(user_id=user_id)
        db.add(prefs)
        await db.flush()
    if (prefs.category_preferences or {}).get(category, True) is False:
        return None
    stmt = insert(Notification).values(
        user_id=user_id, notification_type=category, title=title[:200], message=message[:2000],
        related_entity_type=entity_type, related_entity_id=entity_id, priority=priority,
        dedupe_key=dedupe_key[:200], expires_at=expires_at or (datetime.now(timezone.utc) + timedelta(days=settings.NOTIFICATION_EXPIRY_DAYS)),
    ).on_conflict_do_nothing(constraint="uq_notifications_user_dedupe").returning(Notification.id)
    notification_id = (await db.execute(stmt)).scalar_one_or_none()
    if notification_id is None:
        return None
    notification = await db.get(Notification, notification_id)
    channels = []
    if prefs.in_app_enabled: channels.append("in_app")
    if prefs.email_enabled: channels.append("email")
    if prefs.whatsapp_enabled and prefs.whatsapp_opted_in and prefs.whatsapp_phone: channels.append("whatsapp")
    for channel in channels:
        db.add(NotificationDelivery(notification_id=notification.id, channel=channel,
                                    delivery_status="delivered" if channel == "in_app" else "queued",
                                    delivered_at=datetime.now(timezone.utc) if channel == "in_app" else None))
    return notification


async def create_registration_notification(db: AsyncSession, user: User) -> None:
    """Enqueue the welcome message transactionally with account creation."""
    prefs = NotificationPreference(user_id=user.id)
    db.add(prefs)
    await db.flush()
    notification = Notification(user_id=user.id, notification_type="registration", title="Welcome to JobPilot AI",
        message="Your account is ready. Complete your candidate profile to receive relevant job recommendations.",
        priority="normal", dedupe_key="registration-welcome",
        expires_at=datetime.now(timezone.utc) + timedelta(days=settings.NOTIFICATION_EXPIRY_DAYS))
    db.add(notification)
    await db.flush()
    now = datetime.now(timezone.utc)
    if prefs.in_app_enabled:
        db.add(NotificationDelivery(notification_id=notification.id, channel="in_app", delivery_status="delivered", delivered_at=now))
    if prefs.email_enabled:
        db.add(NotificationDelivery(notification_id=notification.id, channel="email", delivery_status="queued"))
