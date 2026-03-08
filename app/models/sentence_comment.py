"""
문장 SNS 댓글 모델
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import relationship

from app.core.database import Base


class SentenceComment(Base):
    """문장 SNS 댓글"""

    __tablename__ = "sentence_comments"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    post_id = Column(Integer, ForeignKey("sentence_posts.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    post = relationship("SentencePost", back_populates="comments")
    user = relationship("User")

    def __repr__(self):
        return f"<SentenceComment(id={self.id}, post_id={self.post_id}, user_id={self.user_id})>"
