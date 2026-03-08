"""
마이페이지 사용자 프로필(아바타/기본 정보) 모델
"""

from sqlalchemy import Column, Date, ForeignKey, Integer, String, TIMESTAMP
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class MyPageProfile(Base):
    """사용자별 마이페이지 프로필 정보"""

    __tablename__ = "mypage_profiles"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    avatar_url = Column(String(500), nullable=True)
    birth_date = Column(Date, nullable=True)
    gender = Column(String(20), nullable=True)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="mypage_profile")
