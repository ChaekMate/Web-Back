"""
마이페이지 사용자 설정 모델
"""

from sqlalchemy import Boolean, Column, ForeignKey, Integer, TIMESTAMP
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class MyPageSetting(Base):
    """사용자별 마이페이지 알림 설정"""

    __tablename__ = "mypage_settings"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    email_notice = Column(Boolean, default=True, nullable=False)
    sms_notice = Column(Boolean, default=False, nullable=False)
    marketing_notice = Column(Boolean, default=False, nullable=False)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now())

    user = relationship("User", back_populates="mypage_setting")
