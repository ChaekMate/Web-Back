"""
콘텐츠 신고 스키마
"""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.models.content_report import ContentReportStatus, ContentReportTargetType


class ContentReportCreateRequest(BaseModel):
    target_type: ContentReportTargetType
    target_id: int = Field(..., ge=1)
    reason: str = Field(..., min_length=1, max_length=120)
    details: Optional[str] = Field(default=None, max_length=2000)


class ContentReportStatusUpdateRequest(BaseModel):
    status: ContentReportStatus


class ContentReportResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    reporter_id: int
    target_type: ContentReportTargetType
    target_id: int
    reason: str
    details: Optional[str] = None
    status: ContentReportStatus
    created_at: datetime
    updated_at: datetime

class ContentReportListResponse(BaseModel):
    total: int
    items: list[ContentReportResponse]
