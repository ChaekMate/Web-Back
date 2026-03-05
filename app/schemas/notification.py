"""
알림 스키마
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel

from app.models.notification import NotificationType


class NotificationResponse(BaseModel):
    id: int
    type: NotificationType
    title: str
    message: str
    target_url: Optional[str] = None
    is_read: bool
    read_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True


class NotificationListData(BaseModel):
    items: list[NotificationResponse]
    total: int
    unread_count: int


class NotificationListResponse(BaseModel):
    success: bool
    data: NotificationListData


class NotificationUnreadCountResponse(BaseModel):
    success: bool
    data: dict


class NotificationReadResponse(BaseModel):
    success: bool
    data: dict

