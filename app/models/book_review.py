"""
도서 리뷰 모델
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    ForeignKey,
    Integer,
    String,
    Text,
    TIMESTAMP,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class BookReview(Base):
    """도서 리뷰 테이블"""

    __tablename__ = "book_reviews"
    __table_args__ = (
        UniqueConstraint("book_id", "user_id", name="uq_book_review_book_user"),
        CheckConstraint("rating >= 1 AND rating <= 5", name="ck_book_review_rating_range"),
    )

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    book_id = Column(Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    rating = Column(Integer, nullable=False)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    pros = Column(Text, nullable=True)
    cons = Column(Text, nullable=True)
    recommend_to = Column(Text, nullable=True)  # JSON 문자열 배열
    has_spoiler = Column(Boolean, nullable=False, default=False)
    visibility = Column(String(20), nullable=False, default="public")
    helpful_count = Column(Integer, nullable=False, default=0)

    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    book = relationship("Book")
    user = relationship("User")
    helpful_votes = relationship(
        "BookReviewHelpfulVote",
        back_populates="review",
        cascade="all, delete-orphan",
    )
    comments = relationship(
        "BookReviewComment",
        back_populates="review",
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<BookReview(id={self.id}, book_id={self.book_id}, user_id={self.user_id}, rating={self.rating})>"
