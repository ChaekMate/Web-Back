"""
AI 추천 관련 스키마
"""

from pydantic import BaseModel, ConfigDict, Field
from typing import List, Optional
from datetime import datetime


class ChatMessage(BaseModel):
    """채팅 메시지"""
    role: str = Field(..., description="메시지 역할 (user/assistant)")
    content: str = Field(..., description="메시지 내용")


class RecommendationRequest(BaseModel):
    """추천 요청"""
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "message": "업무 스트레스를 풀 수 있는 힐링 도서 추천해줘"
            }
        }
    )

    message: str = Field(..., min_length=1, max_length=1000, description="사용자 메시지")
    book_count: Optional[int] = Field(default=None, ge=1, le=5, description="추천받고 싶은 도서 수 (기본 3, 최대 5)")


class RecommendedBookResponse(BaseModel):
    """추천 도서 정보"""
    id: int
    title: str
    author: str
    cover_image: Optional[str]
    description: Optional[str]
    price: Optional[int]
    rating: float
    theme: str
    reason: str = Field(..., description="추천 이유")
    match_score: Optional[float] = Field(default=None, description="개인화 적합도 점수(0~100)")


class RecommendationResponse(BaseModel):
    """추천 응답"""
    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "success": True,
                "message": "업무 스트레스 해소에 도움이 되는 힐링 도서를 추천해드립니다.",
                "books": []
            }
        }
    )

    success: bool
    message: str = Field(..., description="AI 응답 메시지")
    books: List[RecommendedBookResponse]
    ai_provider: Optional[str] = Field(default=None, description="응답 생성 AI 제공자")
    ai_model: Optional[str] = Field(default=None, description="응답 생성 AI 모델")
    fallback_applied: bool = Field(default=False, description="AI 응답 실패로 폴백 추천이 적용되었는지 여부")
    fallback_reason: Optional[str] = Field(default=None, description="폴백이 적용된 경우 원인 코드")
