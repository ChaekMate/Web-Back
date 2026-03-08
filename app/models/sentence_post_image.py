"""
문장 SNS 첨부 이미지 모델
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.core.database import Base


class SentencePostImage(Base):
    """문장 SNS 게시글 첨부 이미지 (게시글당 1개)"""

    __tablename__ = "sentence_post_images"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    post_id = Column(Integer, ForeignKey("sentence_posts.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    image_url = Column(String(500), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    post = relationship("SentencePost", back_populates="post_image")

    def __repr__(self):
        return f"<SentencePostImage(id={self.id}, post_id={self.post_id})>"
