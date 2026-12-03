import re
from datetime import datetime, time
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

class NotificationRead(BaseModel):
    id: UUID
    notification_type: str
    title: str
    message: str
    related_entity_type: str | None
    related_entity_id: UUID | None
    priority: str
    read_at: datetime | None
    created_at: datetime
    expires_at: datetime | None
    delivery_statuses: dict[str, str] = Field(default_factory=dict)
    model_config = ConfigDict(from_attributes=True)

class NotificationPage(BaseModel):
    items: list[NotificationRead]
    page: int
    page_size: int
    total: int

class UnreadCount(BaseModel):
    unread_count: int

class NotificationPreferencesRead(BaseModel):
    email_enabled: bool = True
    whatsapp_enabled: bool = False
    in_app_enabled: bool = True
    category_preferences: dict[str, bool] = Field(default_factory=dict)
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None
    timezone: str = "UTC"
    whatsapp_phone: str | None = None
    whatsapp_opted_in: bool = False
    whatsapp_consent_at: datetime | None = None
    whatsapp_revoked_at: datetime | None = None
    model_config = ConfigDict(from_attributes=True)

class NotificationPreferencesUpdate(BaseModel):
    email_enabled: bool = True
    whatsapp_enabled: bool = False
    in_app_enabled: bool = True
    category_preferences: dict[str, bool] = Field(default_factory=dict, max_length=40)
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None
    timezone: str = Field(default="UTC", max_length=80)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try: ZoneInfo(value)
        except ZoneInfoNotFoundError: raise ValueError("timezone must be a valid IANA timezone") from None
        return value

    @model_validator(mode="after")
    def validate_quiet_hours(self):
        if (self.quiet_hours_start is None) != (self.quiet_hours_end is None):
            raise ValueError("quiet hours start and end must be supplied together")
        return self

class WhatsAppOptIn(BaseModel):
    phone_number: str = Field(min_length=8, max_length=20)
    consent: Literal[True]

    @field_validator("phone_number")
    @classmethod
    def validate_e164(cls, value: str) -> str:
        normalized = value.strip()
        if not re.fullmatch(r"\+[1-9]\d{7,14}", normalized):
            raise ValueError("phone_number must use E.164 format, such as +14155552671")
        return normalized
