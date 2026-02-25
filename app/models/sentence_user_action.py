"""
문장 SNS 사용자 활동(좋아요/저장) 로그 모델
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import relationship

from app.core.database import Base


class SentenceUserAction(Base):
    """문장 SNS 사용자 활동 로그"""

    __tablename__ = "sentence_user_actions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    post_id = Column(Integer, ForeignKey("sentence_posts.id", ondelete="CASCADE"), nullable=False, index=True)
    action_type = Column(String(20), nullable=False, index=True)  # like, bookmark
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)

    user = relationship("User")
    post = relationship("SentencePost")

    def __repr__(self):
        return f"<SentenceUserAction(id={self.id}, user_id={self.user_id}, post_id={self.post_id}, action={self.action_type})>"
