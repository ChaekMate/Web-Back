"""
고객센터 문의 스키마
"""
from pydantic import BaseModel, ConfigDict, Field
from typing import Optional
from datetime import datetime
from app.models.inquiry import InquiryCategory, InquiryStatus


# 문의 생성
class InquiryCreate(BaseModel):
    """문의 생성 요청"""
    category: InquiryCategory
    title: str = Field(..., min_length=1, max_length=200)
    content: str = Field(..., min_length=1)


# 답변 작성 (관리자)
class InquiryAnswer(BaseModel):
    """관리자 답변 요청"""
    admin_reply: str = Field(..., min_length=1)


class InquiryStatusUpdate(BaseModel):
    """문의 상태 변경 요청"""
    status: InquiryStatus
    admin_note: Optional[str] = Field(default=None, max_length=2000)


# 문의 응답
class InquiryResponse(BaseModel):
    """문의 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    category: InquiryCategory
    title: str
    content: str
    status: InquiryStatus
    admin_reply: Optional[str] = None
    replied_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    # 사용자 정보 추가 (관리자용)
    user_email: Optional[str] = None

# 문의 목록 응답
class InquiryListResponse(BaseModel):
    """문의 목록 응답"""
    total: int
    inquiries: list[InquiryResponse]


# 문의 미리보기 (목록용)
class InquiryPreview(BaseModel):
    """문의 미리보기"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: InquiryCategory
    title: str
    status: InquiryStatus
    created_at: datetime
    preview: str  # 내용 일부
    
