"""
추천 실패/폴백 스냅샷 모델
"""

from sqlalchemy import Column, Integer, String, Text, TIMESTAMP, Boolean, ForeignKey
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship

from app.core.database import Base


class RecommendationFailureCase(Base):
    """추천 실패/폴백 케이스 테이블"""
    __tablename__ = "recommendation_failure_cases"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    source_history_id = Column(Integer, nullable=True, index=True)
    source_history_deleted = Column(Boolean, nullable=False, default=False, server_default="false")

    stage = Column(String(32), nullable=False, default="recommend")  # chat_only / recommend
    failure_reason = Column(String(128), nullable=False, default="unknown")
    provider_attempts = Column(Text, nullable=True)
    ai_provider = Column(String(50), nullable=True)
    ai_model = Column(String(120), nullable=True)

    user_message = Column(Text, nullable=False)
    ai_response = Column(Text, nullable=False)
    recommended_book_ids = Column(String(500), nullable=True)
    theme = Column(String(50), nullable=True)

    created_at = Column(TIMESTAMP, server_default=func.now(), index=True)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now())
    source_deleted_at = Column(TIMESTAMP, nullable=True)

    user = relationship("User", back_populates="recommendation_failure_cases")
