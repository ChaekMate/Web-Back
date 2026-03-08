"""
콘텐츠 신고 모델
"""

import enum

from sqlalchemy import Column, Enum as SQLEnum, ForeignKey, Integer, String, Text, TIMESTAMP
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class ContentReportTargetType(str, enum.Enum):
    sentence_post = "sentence_post"
    sentence_comment = "sentence_comment"
    review = "review"
    review_comment = "review_comment"
    other = "other"


class ContentReportStatus(str, enum.Enum):
    open = "open"
    resolved = "resolved"
    rejected = "rejected"


class ContentReport(Base):
    __tablename__ = "content_reports"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    reporter_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    target_type = Column(SQLEnum(ContentReportTargetType), nullable=False, index=True)
    target_id = Column(Integer, nullable=False, index=True)
    reason = Column(String(120), nullable=False)
    details = Column(Text, nullable=True)
    status = Column(SQLEnum(ContentReportStatus), nullable=False, default=ContentReportStatus.open, index=True)
    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now(), nullable=False)

    reporter = relationship("User", back_populates="content_reports")

    def __repr__(self):
        return f"<ContentReport(id={self.id}, target={self.target_type}:{self.target_id}, status={self.status})>"
