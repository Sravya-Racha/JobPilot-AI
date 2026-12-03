import hashlib
import hmac
import uuid
from datetime import datetime, time, timezone
from pydantic import SecretStr, ValidationError
import pytest
from app.core.config import settings
from app.models.notification import NotificationPreference
from app.schemas.notification import NotificationPreferencesUpdate, WhatsAppOptIn
from app.services.notification_providers import DevelopmentEmailProvider, WhatsAppCloudProvider
from app.workers.notification_tasks import quiet_now


def test_preference_schema_validates_iana_timezone_and_quiet_hour_pairing():
    with pytest.raises(ValidationError):
        NotificationPreferencesUpdate(timezone="Mars/Olympus")
    with pytest.raises(ValidationError):
        NotificationPreferencesUpdate(quiet_hours_start=time(22, 0))
    assert NotificationPreferencesUpdate(timezone="Asia/Kolkata").timezone == "Asia/Kolkata"


def test_whatsapp_requires_explicit_consent_and_e164_number():
    with pytest.raises(ValidationError):
        WhatsAppOptIn(phone_number="4155552671", consent=True)
    with pytest.raises(ValidationError):
        WhatsAppOptIn(phone_number="+14155552671", consent=False)
    assert WhatsAppOptIn(phone_number="+14155552671", consent=True).phone_number == "+14155552671"


def test_quiet_hours_respect_timezone_and_overnight_windows():
    prefs = NotificationPreference(user_id=uuid.uuid4(), timezone="Asia/Kolkata",
                                  quiet_hours_start=time(22), quiet_hours_end=time(7))
    assert quiet_now(datetime(2026, 1, 1, 18, 0, tzinfo=timezone.utc), prefs) is True  # 23:30 local
    assert quiet_now(datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc), prefs) is False


def test_whatsapp_adapter_is_disabled_without_configuration(monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", None)
    monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", None)
    monkeypatch.setattr(settings, "WHATSAPP_TEMPLATE_NAME", None)
    assert WhatsAppCloudProvider().enabled is False


def test_development_email_provider_logs_without_delivery(caplog):
    caplog.set_level("INFO")
    reference = DevelopmentEmailProvider().send("candidate@example.com", "Subject", "Message")
    assert reference == "development-log"
    assert "Development email (not delivered)" in caplog.text


def test_webhook_signature_validation_requires_hmac(api, monkeypatch):
    client, _ = api
    monkeypatch.setattr(settings, "WHATSAPP_APP_SECRET", SecretStr("test-app-secret"))
    body = b'{"entry":[]}'
    bad = client.post("/api/v1/notifications/webhooks/whatsapp", content=body, headers={"X-Hub-Signature-256": "sha256=bad"})
    assert bad.status_code == 401
    digest = hmac.new(b"test-app-secret", body, hashlib.sha256).hexdigest()
    good = client.post("/api/v1/notifications/webhooks/whatsapp", content=body, headers={"X-Hub-Signature-256": f"sha256={digest}"})
    assert good.status_code == 204
