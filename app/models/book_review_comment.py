"""
도서 리뷰 댓글 모델
"""

from sqlalchemy import Column, ForeignKey, Integer, Text, TIMESTAMP
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class BookReviewComment(Base):
    __tablename__ = "book_review_comments"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    review_id = Column(Integer, ForeignKey("book_reviews.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_comment_id = Column(
        Integer,
        ForeignKey("book_review_comments.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    content = Column(Text, nullable=False)

    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now(), nullable=False)

    review = relationship("BookReview", back_populates="comments")
    user = relationship("User", back_populates="review_comments")
    parent_comment = relationship("BookReviewComment", remote_side=[id], uselist=False)

    def __repr__(self):
        return f"<BookReviewComment(id={self.id}, review_id={self.review_id}, user_id={self.user_id})>"
