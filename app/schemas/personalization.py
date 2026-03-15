"""
사용자 독서 성향 분석/개인화 비교 스키마
"""

from typing import List, Optional, Literal

from pydantic import BaseModel, Field, field_validator


class TasteProfileAnalyzeRequest(BaseModel):
    """사용자 독서 성향 분석 요청"""

    favorite_book_ids: List[int] = Field(
        ...,
        min_length=2,
        max_length=30,
        description="감명 깊게 읽은 도서 ID 목록",
    )
    avoided_book_ids: List[int] = Field(
        default_factory=list,
        max_length=30,
        description="회피 성향 분석에 반영할 도서 ID 목록",
    )
    include_behavior_signals: bool = Field(
        default=True,
        description="위시리스트/리뷰 행동 신호를 함께 반영할지 여부",
    )

    @field_validator("favorite_book_ids")
    @classmethod
    def validate_unique_favorites(cls, value: List[int]) -> List[int]:
        if len(value) != len(set(value)):
            raise ValueError("favorite_book_ids must not contain duplicates")
        return value

    @field_validator("avoided_book_ids")
    @classmethod
    def validate_unique_avoids(cls, value: List[int]) -> List[int]:
        if len(value) != len(set(value)):
            raise ValueError("avoided_book_ids must not contain duplicates")
        return value


class WeightedPreference(BaseModel):
    """가중치가 있는 선호/회피 항목"""

    name: str
    weight: float = Field(..., ge=0.0, le=1.0)


class PagePreference(BaseModel):
    """페이지 수 선호 정보"""

    min: Optional[int] = None
    max: Optional[int] = None
    avg: Optional[int] = None


class TasteProfileData(BaseModel):
    """성향 프로파일 정보"""

    user_id: int
    source_book_ids: List[int]
    source_explicit_count: int
    source_behavior_count: int
    preferred_themes: List[WeightedPreference]
    preferred_categories: List[WeightedPreference]
    preferred_keywords: List[WeightedPreference]
    avoided_themes: List[WeightedPreference]
    avoided_categories: List[WeightedPreference]
    page_preference: PagePreference
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    summary: Optional[str] = None
    updated_at: Optional[str] = None


class TasteProfileAnalyzeResponse(BaseModel):
    success: bool = True
    message: str
    profile: TasteProfileData
    missing_book_ids: List[int] = Field(default_factory=list)


class PersonalizationConsentUpdateRequest(BaseModel):
    """개인화 동의 상태 업데이트 요청"""

    status: Literal["agreed", "declined"] = Field(
        ...,
        description="개인화 동의 상태 (agreed: 동의, declined: 미동의)",
    )


class PersonalizationConsentStatusResponse(BaseModel):
    """개인화 동의 상태 응답"""

    success: bool = True
    status: Literal["pending", "agreed", "declined"]
    can_use_personalization: bool
    consented_at: Optional[str] = None
    declined_at: Optional[str] = None
    updated_at: Optional[str] = None


class PersonalizedCompareRequest(BaseModel):
    """개인화 도서 비교 요청"""

    book_ids: List[int] = Field(
        ...,
        min_length=2,
        max_length=3,
        description="비교할 도서 ID 리스트 (2~3개)",
    )

    @field_validator("book_ids")
    @classmethod
    def validate_unique_book_ids(cls, value: List[int]) -> List[int]:
        if len(value) != len(set(value)):
            raise ValueError("book_ids must not contain duplicates")
        return value


class PersonalizedBookFit(BaseModel):
    """도서별 사용자 적합도 결과"""

    id: int
    title: str
    author: str
    fit_score: float = Field(..., ge=0.0, le=100.0)
    fit_reason: str
    facet_scores: dict
    ai_fit_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    blended_fit_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    ai_pros: List[str] = Field(default_factory=list)
    ai_cons: List[str] = Field(default_factory=list)
    ai_comment: Optional[str] = None


class PersonalizedCompareResponse(BaseModel):
    success: bool = True
    recommended_book_id: int
    recommended_reason: str
    books: List[PersonalizedBookFit]
    not_found_ids: List[int] = Field(default_factory=list)
    ai_summary: Optional[str] = None
    ai_provider: Optional[str] = None
    ai_model: Optional[str] = None


class BookDiscussionRequest(BaseModel):
    """특정 도서 기반 AI 토론 요청"""

    discussion_id: Optional[str] = Field(default=None, description="기존 토론 세션 ID (있으면 컨텍스트 재사용)")
    book_id: Optional[int] = Field(default=None, ge=1, description="토론 대상 도서 ID (세션 시작 시 필수)")
    topic: Optional[str] = Field(default=None, min_length=2, max_length=300, description="토론 주제 (세션 시작 시 필수)")
    user_message: str = Field(..., min_length=1, max_length=1000, description="사용자 질문/주장")
    include_web_context: bool = Field(default=True, description="각 턴에서 Anthropic Web Search 사용을 허용할지 여부(모델 자동 판단)")
    max_context_chunks: int = Field(default=6, ge=1, le=8, description="토론에 사용할 문맥 조각 최대 개수")


class BookDiscussionResponse(BaseModel):
    success: bool = True
    discussion_id: str
    stance: str
    answer: str
    references: List[str] = Field(default_factory=list)
    context_sources: List[str] = Field(default_factory=list)
    context_chunk_count: int = 0
    used_cached_context: bool = False
    web_search_used: bool = False
    web_search_reference_count: int = 0
    ai_provider: Optional[str] = None
    ai_model: Optional[str] = None
    persona_id: Optional[str] = None
    persona_name: Optional[str] = None


class DiscussionHistoryBook(BaseModel):
    id: int
    title: str
    author: str
    publisher: Optional[str] = None
    cover_image: Optional[str] = None
    description: Optional[str] = None
    price: Optional[int] = None
    rating: Optional[float] = None


class DiscussionHistoryTurn(BaseModel):
    user: str = ""
    assistant: str = ""
    provider: Optional[str] = None
    model: Optional[str] = None
    persona_id: Optional[str] = None
    persona_name: Optional[str] = None
    created_at: Optional[str] = None


class DiscussionHistoryItem(BaseModel):
    discussion_id: str
    book_id: int
    topic: str
    turn_count: int = 0
    last_user_message: str = ""
    last_assistant_message: str = ""
    book: Optional[DiscussionHistoryBook] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class DiscussionHistoryListResponse(BaseModel):
    success: bool = True
    total: int
    data: List[DiscussionHistoryItem] = Field(default_factory=list)


class DiscussionHistoryDetailResponse(BaseModel):
    success: bool = True
    data: DiscussionHistoryItem
    conversation_history: List[DiscussionHistoryTurn] = Field(default_factory=list)
