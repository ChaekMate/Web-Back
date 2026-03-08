"""
공지사항 스키마
"""
from pydantic import BaseModel, ConfigDict, Field
from typing import Optional
from datetime import datetime
from enum import Enum


class NoticeType(str, Enum):
    """공지사항 유형"""
    IMPORTANT = "important"      # 대문자로 변경
    NOTICE = "notice"            # 대문자로 변경
    UPDATE = "update"            # 대문자로 변경
    EVENT = "event"              # 대문자로 변경
    MAINTENANCE = "maintenance"  # 대문자로 변경


# 공지사항 생성
class NoticeCreate(BaseModel):
    """공지사항 생성 요청 (관리자)"""
    type: NoticeType
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1)
    is_published: bool = True


# 공지사항 수정
class NoticeUpdate(BaseModel):
    """공지사항 수정 요청 (관리자)"""
    type: Optional[NoticeType] = None
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    content: Optional[str] = Field(None, min_length=1)
    is_published: Optional[bool] = None


# 공지사항 응답
class NoticeResponse(BaseModel):
    """공지사항 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    author_id: int
    type: NoticeType
    title: str
    content: str
    is_published: bool
    view_count: int
    created_at: datetime
    updated_at: datetime
    
    # 작성자 정보
    author_email: Optional[str] = None

# 공지사항 목록 응답
class NoticeListResponse(BaseModel):
    """공지사항 목록 응답"""
    total: int
    notices: list[NoticeResponse]


# 공지사항 미리보기 (목록용)
class NoticePreview(BaseModel):
    """공지사항 미리보기"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: NoticeType
    title: str
    view_count: int
    created_at: datetime
    
