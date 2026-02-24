"""
도서 리뷰 도움돼요 투표 모델
"""

from sqlalchemy import Column, ForeignKey, Integer, TIMESTAMP, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class BookReviewHelpfulVote(Base):
    """도서 리뷰 도움돼요 투표 테이블"""

    __tablename__ = "book_review_helpful_votes"
    __table_args__ = (
        UniqueConstraint("review_id", "user_id", name="uq_book_review_helpful_vote"),
    )

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    review_id = Column(Integer, ForeignKey("book_reviews.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)

    # Relationships
    review = relationship("BookReview", back_populates="helpful_votes")
    user = relationship("User")

    def __repr__(self):
        return f"<BookReviewHelpfulVote(review_id={self.review_id}, user_id={self.user_id})>"
