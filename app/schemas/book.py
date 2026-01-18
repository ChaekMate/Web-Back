from pydantic import BaseModel, Field
from typing import Optional, List, Dict
from datetime import date, datetime


class BookBase(BaseModel):
    """도서 기본 정보"""
    id: int  # ✅ str → int로 수정 (모델과 일치)
    title: str
    author: str
    publisher: Optional[str] = None
    cover_image: Optional[str] = None
    price: Optional[int] = None
    rating: Optional[float] = 0.0
    
    class Config:
        from_attributes = True


class BookDetail(BookBase):
    """도서 상세 정보"""
    isbn: Optional[str] = None
    description: Optional[str] = None
    review_count: int = 0
    theme: Optional[str] = None
    category: Optional[str] = None
    keywords: Optional[str] = None
    published_date: Optional[date] = None
    page_count: Optional[int] = None
    
    # ✨ 제휴 링크 추가
    purchase_links: Optional[Dict[str, Optional[str]]] = None
    
    created_at: datetime
    
    class Config:
        from_attributes = True
    
    # ✨ ORM 객체에서 변환 시 제휴 링크 자동 생성
    @classmethod
    def from_orm(cls, obj):
        # 기본 필드 먼저 로드
        data = {
            "id": obj.id,
            "title": obj.title,
            "author": obj.author,
            "publisher": obj.publisher,
            "cover_image": obj.cover_image,
            "price": obj.price,
            "rating": obj.rating,
            "isbn": obj.isbn,
            "description": obj.description,
            "review_count": obj.review_count,
            "theme": obj.theme,
            "category": obj.category,
            "keywords": obj.keywords,
            "published_date": obj.published_date,
            "page_count": obj.page_count,
            "created_at": obj.created_at,
            # ✨ 제휴 링크 객체 생성
            "purchase_links": {
                "coupang": obj.coupang_link,
                "aladin": obj.aladin_link,
                "yes24": obj.yes24_link,
                "kyobo": obj.kyobo_link
            }
        }
        return cls(**data)


class BookResponse(BookBase):
    """도서 목록 응답"""
    pass


class BookDetailResponse(BookDetail):
    """도서 상세 응답"""
    pass


class BookListResponse(BaseModel):
    """도서 목록 응답"""
    books: List[BookResponse]
    total: Optional[int] = None
    limit: Optional[int] = None
    offset: Optional[int] = None


class RecommendedBook(BookBase):
    """AI 추천 도서"""
    reason: str
    match_score: Optional[float] = None


class RecommendedBookList(BaseModel):
    """AI 추천 도서 목록"""
    books: List[RecommendedBook]
    explanation: Optional[str] = None


class BookCreate(BaseModel):
    """도서 생성"""
    title: str = Field(..., min_length=1, max_length=500)
    author: str = Field(..., min_length=1, max_length=200)
    publisher: Optional[str] = Field(None, max_length=200)
    isbn: Optional[str] = Field(None, max_length=20)
    cover_image: Optional[str] = None
    description: Optional[str] = None
    price: Optional[int] = Field(None, ge=0)
    theme: Optional[str] = Field(None, pattern="^(work|healing|growth|goals)$")
    category: Optional[str] = None
    published_date: Optional[date] = None
    page_count: Optional[int] = Field(None, ge=1)


class BookUpdate(BaseModel):
    """도서 수정"""
    title: Optional[str] = Field(None, min_length=1, max_length=500)
    author: Optional[str] = Field(None, min_length=1, max_length=200)
    publisher: Optional[str] = Field(None, max_length=200)
    price: Optional[int] = Field(None, ge=0)
    rating: Optional[float] = Field(None, ge=0.0, le=5.0)
    theme: Optional[str] = Field(None, pattern="^(work|healing|growth|goals)$")
    is_popular: Optional[bool] = None
    is_curator_pick: Optional[bool] = None