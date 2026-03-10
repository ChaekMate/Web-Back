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


def normalize_author_separators(author: str) -> str:
    """여러 저자 구분자를 ', ' 형식으로 통일한다."""
    if not author:
        return ""

    normalized = _AUTHOR_SEPARATOR_PATTERN.sub(", ", author.strip())
    normalized = re.sub(r"\s*,\s*", ", ", normalized)
    normalized = _MULTI_COMMA_PATTERN.sub(", ", normalized)
    return normalized.strip(" ,")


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
    source_name = Column(String(50), nullable=True, index=True)
    metadata_synced_at = Column(TIMESTAMP, nullable=True, index=True)
    ai_description_summary = Column(Text, nullable=True)
    ai_generated_at = Column(TIMESTAMP, nullable=True, index=True)
    ai_provider = Column(String(50), nullable=True)
    ai_model = Column(String(120), nullable=True)
    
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

    @validates("author")
    def _normalize_author(self, key, value):
        normalized = normalize_author_separators(value or "")
        return normalized or (value or "")
    
    def __repr__(self):
        return f"<Book(id={self.id}, title='{self.title}', author='{self.author}')>"
