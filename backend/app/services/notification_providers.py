import logging
import smtplib
from email.message import EmailMessage
from typing import Protocol
import httpx
from app.core.config import settings

logger = logging.getLogger(__name__)

class EmailProvider(Protocol):
    def send(self, recipient: str, subject: str, body: str) -> str | None: ...

class DevelopmentEmailProvider:
    def send(self, recipient: str, subject: str, body: str) -> str:
        logger.info("Development email (not delivered) to=%s subject=%s body=%s", recipient, subject, body)
        return "development-log"

class SMTPEmailProvider:
    def send(self, recipient: str, subject: str, body: str) -> str | None:
        if not settings.SMTP_HOST:
            raise RuntimeError("SMTP is selected but SMTP_HOST is not configured")
        message = EmailMessage()
        message["From"] = settings.EMAIL_FROM
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as client:
            if settings.SMTP_STARTTLS: client.starttls()
            if settings.SMTP_USERNAME:
                client.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD.get_secret_value() if settings.SMTP_PASSWORD else "")
            client.send_message(message)
        return None

def email_provider() -> EmailProvider:
    return SMTPEmailProvider() if settings.EMAIL_BACKEND.lower() == "smtp" else DevelopmentEmailProvider()

class WhatsAppCloudProvider:
    """Meta WhatsApp Cloud API adapter; requires a configured, approved template."""
    @property
    def enabled(self) -> bool:
        return bool(settings.WHATSAPP_PHONE_NUMBER_ID and settings.WHATSAPP_ACCESS_TOKEN and settings.WHATSAPP_TEMPLATE_NAME)

    async def send_template(self, recipient: str, title: str, message: str) -> str:
        if not self.enabled:
            raise RuntimeError("WhatsApp delivery is disabled or missing configuration")
        url = f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages"
        payload = {"messaging_product": "whatsapp", "to": recipient, "type": "template", "template": {
            "name": settings.WHATSAPP_TEMPLATE_NAME, "language": {"code": settings.WHATSAPP_TEMPLATE_LANGUAGE},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": title[:200]}, {"type": "text", "text": message[:1000]}]}]}}
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(url, json=payload, headers={"Authorization": f"Bearer {settings.WHATSAPP_ACCESS_TOKEN.get_secret_value()}"})
            response.raise_for_status()
            result = response.json()
        messages = result.get("messages") or []
        if not messages or not messages[0].get("id"):
            raise RuntimeError("WhatsApp provider response did not include a message reference")
        return str(messages[0]["id"])
