"""
Notification Pydantic 스키마
"""
import uuid
from datetime import datetime, time

from pydantic import BaseModel, Field

from src.models.notification import (
    NotificationChannel,
    NotificationStatus,
    NotificationType,
)


# ── 내부 발송 요청 ────────────────────────────────────
class NotificationSend(BaseModel):
    """알림 발송 요청 (내부용)"""
    user_id: uuid.UUID
    type: NotificationType
    channels: list[NotificationChannel]
    title: str
    message: str
    data: dict | None = None


# ── 알림 응답 ──────────────────────────────────────────
class NotificationResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    type: NotificationType
    channel: NotificationChannel
    title: str
    message: str
    data: dict | None
    status: NotificationStatus
    sent_at: datetime | None
    read_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}


class NotificationListResponse(BaseModel):
    total: int
    page: int
    size: int
    notifications: list[NotificationResponse]


class UnreadCountResponse(BaseModel):
    count: int


# ── 알림 설정 ──────────────────────────────────────────
class PreferenceUpdate(BaseModel):
    push_enabled: bool | None = None
    sms_enabled: bool | None = None
    email_enabled: bool | None = None
    kakao_enabled: bool | None = None
    marketing_enabled: bool | None = None
    quiet_hours_start: time | None = None
    quiet_hours_end: time | None = None


class PreferenceResponse(BaseModel):
    user_id: uuid.UUID
    push_enabled: bool
    sms_enabled: bool
    email_enabled: bool
    kakao_enabled: bool
    marketing_enabled: bool
    quiet_hours_start: time | None
    quiet_hours_end: time | None

    model_config = {"from_attributes": True}
