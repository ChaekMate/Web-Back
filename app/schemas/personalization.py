"""
사용자 독서 성향 분석/개인화 비교 스키마
"""

from typing import List, Optional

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


class PersonalizedCompareResponse(BaseModel):
    success: bool = True
    recommended_book_id: int
    recommended_reason: str
    books: List[PersonalizedBookFit]
    not_found_ids: List[int] = Field(default_factory=list)
