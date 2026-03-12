"""
도서 모델
"""

import re

from sqlalchemy import Column, Integer, String, Float, Boolean, Date, Text, TIMESTAMP, ForeignKey
from sqlalchemy.orm import relationship, validates
from sqlalchemy.sql import func
from app.core.database import Base


_AUTHOR_SEPARATOR_PATTERN = re.compile(r"\s*\^\s*")
_MULTI_COMMA_PATTERN = re.compile(r"(,\s*){2,}")
_BOOK_STRING_LIMITS = {
    "title": 500,
    "author": 200,
    "publisher": 200,
    "cover_image": 500,
    "theme": 50,
    "category": 100,
    "keywords": 500,
}


def normalize_author_separators(author: str) -> str:
    """여러 저자 구분자를 ', ' 형식으로 통일한다."""
    if not author:
        return ""

    normalized = _AUTHOR_SEPARATOR_PATTERN.sub(", ", author.strip())
    normalized = re.sub(r"\s*,\s*", ", ", normalized)
    normalized = _MULTI_COMMA_PATTERN.sub(", ", normalized)
    return normalized.strip(" ,")


def clamp_book_text(value: str, limit: int) -> str:
    return (value or "").strip()[:limit]


class Book(Base):
    """도서 테이블"""
    __tablename__ = "books"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    title = Column(String(500), nullable=False, index=True)
    author = Column(String(200), nullable=False, index=True)
    publisher = Column(String(200))
    isbn = Column(String(20), unique=True, index=True)
    cover_image = Column(String(500))
    description = Column(Text)
    price = Column(Integer, default=0)
    rating = Column(Float, default=0.0)
    review_count = Column(Integer, default=0)
    theme = Column(String(50), index=True)
    category = Column(String(100))  # 기존 텍스트 카테고리 (하위 호환용)
    keywords = Column(String(500))
    is_popular = Column(Boolean, default=False, index=True)
    is_curator_pick = Column(Boolean, default=False, index=True)
    published_date = Column(Date, index=True)
    page_count = Column(Integer)
    created_at = Column(TIMESTAMP, server_default=func.now())
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now(), index=True)
    age_group = Column(String, nullable=True)
    
    # 제휴 링크
    coupang_link = Column(String, nullable=True)
    aladin_link = Column(String, nullable=True)
    kyobo_link = Column(String, nullable=True)
    yes24_link = Column(String, nullable=True)
    
    # 수익 추적
    click_count = Column(Integer, default=0)
    purchase_count = Column(Integer, default=0)
    
    # ✨ 카테고리 관계 (새로 추가)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=True, index=True)
    
    # Relationships
    category_rel = relationship("Category", back_populates="books")

    @validates("title", "publisher", "cover_image", "theme", "category", "keywords")
    def _clamp_string_fields(self, key, value):
        limit = _BOOK_STRING_LIMITS.get(key)
        if limit is None:
            return value
        return clamp_book_text(value or "", limit) or None

    @validates("author")
    def _normalize_author(self, key, value):
        normalized = normalize_author_separators(value or "")
        return clamp_book_text(normalized or (value or ""), _BOOK_STRING_LIMITS["author"]) or "저자 미상"
    
    def __repr__(self):
        return f"<Book(id={self.id}, title='{self.title}', author='{self.author}')>"
