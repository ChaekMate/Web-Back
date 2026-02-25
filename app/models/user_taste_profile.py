"""
사용자 독서 성향 프로파일 모델
"""

from sqlalchemy import Column, Float, ForeignKey, Integer, Text, TIMESTAMP
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class UserTasteProfile(Base):
    """사용자별 독서 성향 프로파일 (1:1)"""

    __tablename__ = "user_taste_profiles"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    # 프로파일 생성 근거
    source_book_ids = Column(Text, nullable=True)  # 쉼표 구분 ID
    source_explicit_count = Column(Integer, nullable=False, default=0)
    source_behavior_count = Column(Integer, nullable=False, default=0)

    # 선호/회피 프로파일(JSON 문자열)
    preferred_themes = Column(Text, nullable=True)
    preferred_categories = Column(Text, nullable=True)
    preferred_keywords = Column(Text, nullable=True)
    avoided_themes = Column(Text, nullable=True)
    avoided_categories = Column(Text, nullable=True)

    # 길이 성향
    page_count_min = Column(Integer, nullable=True)
    page_count_max = Column(Integer, nullable=True)
    page_count_avg = Column(Integer, nullable=True)

    # 해석 결과
    confidence_score = Column(Float, nullable=False, default=0.0)
    profile_summary = Column(Text, nullable=True)
    profile_version = Column(Integer, nullable=False, default=1)

    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user = relationship("User", back_populates="taste_profile")

    def __repr__(self):
        return f"<UserTasteProfile(id={self.id}, user_id={self.user_id}, confidence={self.confidence_score})>"
