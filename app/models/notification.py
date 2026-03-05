"""
사용자 알림 모델
"""

from datetime import datetime
import enum

from sqlalchemy import Boolean, Column, DateTime, Enum as SQLEnum, ForeignKey, Integer, String, Text, TIMESTAMP
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class NotificationType(str, enum.Enum):
    sentence_comment = "sentence_comment"
    sentence_comment_reply = "sentence_comment_reply"
    sentence_like = "sentence_like"
    sentence_bookmark = "sentence_bookmark"
    user_follow = "user_follow"

    inquiry_received = "inquiry_received"
    inquiry_replied = "inquiry_replied"
    inquiry_reply_updated = "inquiry_reply_updated"
    inquiry_status_changed = "inquiry_status_changed"

    partnership_inquiry_received = "partnership_inquiry_received"
    partnership_additional_info_requested = "partnership_additional_info_requested"

    review_helpful = "review_helpful"
    review_comment = "review_comment"
    review_comment_reply = "review_comment_reply"

    notice_published = "notice_published"
    event_starting_soon = "event_starting_soon"
    event_ending_soon = "event_ending_soon"
    event_result_announced = "event_result_announced"

    admin_report_received = "admin_report_received"
    admin_inquiry_backlog = "admin_inquiry_backlog"
    admin_notification_delivery_failed = "admin_notification_delivery_failed"
    admin_notification_queue_backlog = "admin_notification_queue_backlog"


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    type = Column(SQLEnum(NotificationType), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    target_url = Column(String(500), nullable=True)

    is_read = Column(Boolean, nullable=False, default=False, index=True)
    read_at = Column(DateTime, nullable=True)
    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False, index=True)

    user = relationship("User", back_populates="notifications")

    def mark_read(self) -> None:
        self.is_read = True
        self.read_at = datetime.utcnow()
