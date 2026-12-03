import hashlib
import hmac
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.dependencies.auth import require_active_user
from app.core.config import settings
from app.db.session import get_db
from app.models.notification import Notification, NotificationDelivery, NotificationPreference
from app.models.user import User
from app.schemas.notification import NotificationPage, NotificationRead, NotificationPreferencesRead, NotificationPreferencesUpdate, UnreadCount, WhatsAppOptIn

router = APIRouter(prefix="/notifications", tags=["notifications"])
webhook_router = APIRouter(prefix="/notifications/webhooks", tags=["notification-webhooks"])

def _prefs_read(prefs: NotificationPreference | None) -> NotificationPreferencesRead:
    return NotificationPreferencesRead.model_validate(prefs) if prefs else NotificationPreferencesRead()

async def _notification_read(db: AsyncSession, item: Notification) -> NotificationRead:
    rows = (await db.execute(select(NotificationDelivery.channel, NotificationDelivery.delivery_status).where(NotificationDelivery.notification_id == item.id))).all()
    result = NotificationRead.model_validate(item)
    result.delivery_statuses = {channel: delivery_status for channel, delivery_status in rows}
    return result

@router.get("", response_model=NotificationPage)
async def list_notifications(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                             unread_only: bool = False, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    filters = [Notification.user_id == user.id, (Notification.expires_at.is_(None) | (Notification.expires_at > datetime.now(timezone.utc)))]
    if unread_only: filters.append(Notification.read_at.is_(None))
    try:
        prefs = await db.get(NotificationPreference, user.id)
        if prefs is not None and not prefs.in_app_enabled:
            return NotificationPage(items=[], page=page, page_size=page_size, total=0)
        total = int((await db.execute(select(func.count()).select_from(Notification).where(*filters))).scalar_one())
        items = list((await db.execute(select(Notification).where(*filters).order_by(Notification.created_at.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all())
        return NotificationPage(items=[await _notification_read(db, item) for item in items], page=page, page_size=page_size, total=total)
    except SQLAlchemyError as exc: raise HTTPException(503, "Notifications are temporarily unavailable") from exc

@router.get("/unread-count", response_model=UnreadCount)
async def unread_count(db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    try:
        prefs = await db.get(NotificationPreference, user.id)
        if prefs is not None and not prefs.in_app_enabled: return UnreadCount(unread_count=0)
        value = await db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None), (Notification.expires_at.is_(None) | (Notification.expires_at > datetime.now(timezone.utc)))))
        return UnreadCount(unread_count=int(value or 0))
    except SQLAlchemyError as exc: raise HTTPException(503, "Unread count is temporarily unavailable") from exc

@router.post("/{notification_id}/read", response_model=NotificationRead)
async def mark_read(notification_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    try:
        item = (await db.execute(select(Notification).where(Notification.id == notification_id, Notification.user_id == user.id).with_for_update())).scalar_one_or_none()
        if item is None: raise HTTPException(404, "Notification not found")
        if item.read_at is None: item.read_at = datetime.now(timezone.utc)
        await db.commit()
        return await _notification_read(db, item)
    except HTTPException: await db.rollback(); raise
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Notification could not be marked read") from exc

@router.post("/read-all", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    try:
        await db.execute(update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None)).values(read_at=datetime.now(timezone.utc)))
        await db.commit()
        return Response(status_code=204)
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Notifications could not be marked read") from exc

@router.get("/preferences", response_model=NotificationPreferencesRead)
async def get_preferences(db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    try: return _prefs_read(await db.get(NotificationPreference, user.id))
    except SQLAlchemyError as exc: raise HTTPException(503, "Notification preferences are temporarily unavailable") from exc

@router.put("/preferences", response_model=NotificationPreferencesRead)
async def update_preferences(payload: NotificationPreferencesUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    try:
        prefs = await db.get(NotificationPreference, user.id)
        if prefs is None: prefs = NotificationPreference(user_id=user.id); db.add(prefs)
        for key, value in payload.model_dump().items(): setattr(prefs, key, value)
        # A preference toggle is not WhatsApp consent; only the opt-in endpoint may grant it.
        if not prefs.whatsapp_opted_in: prefs.whatsapp_enabled = False
        await db.commit(); await db.refresh(prefs)
        return _prefs_read(prefs)
    except IntegrityError: await db.rollback(); raise HTTPException(422, "Notification preferences are invalid") from None
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Notification preferences could not be saved") from exc

@router.post("/whatsapp/opt-in", response_model=NotificationPreferencesRead)
async def whatsapp_opt_in(payload: WhatsAppOptIn, db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    try:
        prefs = await db.get(NotificationPreference, user.id)
        if prefs is None: prefs = NotificationPreference(user_id=user.id); db.add(prefs)
        prefs.whatsapp_phone = payload.phone_number; prefs.whatsapp_opted_in = True; prefs.whatsapp_enabled = True
        prefs.whatsapp_consent_at = datetime.now(timezone.utc); prefs.whatsapp_revoked_at = None
        await db.commit(); await db.refresh(prefs); return _prefs_read(prefs)
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "WhatsApp consent could not be saved") from exc

@router.post("/whatsapp/opt-out", response_model=NotificationPreferencesRead)
async def whatsapp_opt_out(db: AsyncSession = Depends(get_db), user: User = Depends(require_active_user)):
    try:
        prefs = await db.get(NotificationPreference, user.id)
        if prefs is None: prefs = NotificationPreference(user_id=user.id); db.add(prefs)
        prefs.whatsapp_opted_in = False; prefs.whatsapp_enabled = False; prefs.whatsapp_phone = None
        prefs.whatsapp_revoked_at = datetime.now(timezone.utc)
        await db.commit(); await db.refresh(prefs); return _prefs_read(prefs)
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "WhatsApp opt-out could not be saved") from exc

@webhook_router.get("/whatsapp")
async def verify_whatsapp_webhook(request: Request):
    token = settings.WHATSAPP_WEBHOOK_VERIFY_TOKEN
    if token is None: raise HTTPException(503, "WhatsApp webhook is not configured")
    params = request.query_params
    supplied = params.get("hub.verify_token", "")
    if params.get("hub.mode") != "subscribe" or not hmac.compare_digest(supplied, token.get_secret_value()): raise HTTPException(403, "Webhook verification failed")
    return Response(content=params.get("hub.challenge", ""), media_type="text/plain")

@webhook_router.post("/whatsapp", status_code=204)
async def whatsapp_status_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    secret = settings.WHATSAPP_APP_SECRET
    if secret is None: raise HTTPException(503, "WhatsApp webhook is not configured")
    body = await request.body()
    signature = request.headers.get("X-Hub-Signature-256", "")
    expected = "sha256=" + hmac.new(secret.get_secret_value().encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected): raise HTTPException(401, "Webhook signature is invalid")
    try:
        payload = await request.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("entry", []), list):
            raise ValueError("Invalid webhook envelope")
        statuses = []
        for entry in payload.get("entry", []):
            if not isinstance(entry, dict) or not isinstance(entry.get("changes", []), list): continue
            for change in entry.get("changes", []):
                if not isinstance(change, dict): continue
                value = change.get("value", {})
                if isinstance(value, dict) and isinstance(value.get("statuses", []), list):
                    statuses.extend(event for event in value.get("statuses", []) if isinstance(event, dict))
        mapping = {"sent": "sent", "delivered": "delivered", "read": "delivered", "failed": "failed"}
        for event in statuses:
            ref, state = event.get("id"), mapping.get(event.get("status"))
            if not ref or not state: continue
            delivery = (await db.execute(select(NotificationDelivery).where(NotificationDelivery.channel == "whatsapp", NotificationDelivery.provider_reference == ref).with_for_update())).scalar_one_or_none()
            if delivery:
                delivery.delivery_status = state
                if state == "delivered": delivery.delivered_at = datetime.now(timezone.utc)
                if state == "failed": delivery.last_error = "Provider reported delivery failure"
        await db.commit()
        return Response(status_code=204)
    except SQLAlchemyError as exc: await db.rollback(); raise HTTPException(503, "Webhook status could not be recorded") from exc
    except ValueError: raise HTTPException(400, "Webhook payload is invalid") from None
