"""
사용자 모델
"""

from sqlalchemy import Column, Integer, String, Boolean, TIMESTAMP
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from app.core.database import Base


class User(Base):
    """사용자 테이블"""
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    hashed_password = Column(String(255), nullable=False)
    name = Column(String(100), nullable=False)
    nickname = Column(String(100), nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(TIMESTAMP, server_default=func.now())
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now())
    is_admin = Column(Boolean, default=False, nullable=False)
    
    # OAuth 필드 (소셜 로그인용)
    oauth_provider = Column(String(50), nullable=True)  # "google", "kakao", "naver"
    oauth_id = Column(String(255), nullable=True)  # OAuth 제공자의 사용자 ID

    # Relationship
    recommendation_histories = relationship("RecommendationHistory", back_populates="user")
    recommendation_failure_cases = relationship("RecommendationFailureCase", back_populates="user")
    wishlists = relationship("Wishlist", back_populates="user", cascade="all, delete-orphan")
    mypage_setting = relationship(
        "MyPageSetting", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    mypage_profile = relationship(
        "MyPageProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    taste_profile = relationship(
        "UserTasteProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    personalization_consent = relationship(
        "UserPersonalizationConsent", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    phone_number_row = relationship(
        "UserPhoneNumber", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    review_comments = relationship(
        "BookReviewComment",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    content_reports = relationship(
        "ContentReport",
        back_populates="reporter",
        cascade="all, delete-orphan",
    )
    notifications = relationship(
        "Notification", back_populates="user", cascade="all, delete-orphan"
    )
