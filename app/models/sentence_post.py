"""
문장 SNS 게시글 모델
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.core.database import Base


class SentencePost(Base):
    """문장 SNS 게시글"""

    __tablename__ = "sentence_posts"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    book_id = Column(Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True)

    sentence_text = Column(Text, nullable=False)
    page_number = Column(Integer, nullable=True)
    thoughts = Column(Text, nullable=True)
    hashtags = Column(Text, nullable=True)  # comma separated, ex) "#위로,#성장"
    visibility = Column(String(20), nullable=False, default="public", index=True)

    like_count = Column(Integer, nullable=False, default=0)
    comment_count = Column(Integer, nullable=False, default=0)
    bookmark_count = Column(Integer, nullable=False, default=0)

    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    user = relationship("User")
    book = relationship("Book")
    comments = relationship("SentenceComment", back_populates="post", cascade="all, delete-orphan")
    post_image = relationship("SentencePostImage", back_populates="post", uselist=False, cascade="all, delete-orphan")

    def __repr__(self):
        return f"<SentencePost(id={self.id}, user_id={self.user_id}, book_id={self.book_id})>"
