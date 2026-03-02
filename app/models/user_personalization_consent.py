"""
사용자 개인화(독서 성향/프로파일) 동의 상태 모델
"""

from sqlalchemy import Column, Integer, String, TIMESTAMP, ForeignKey
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship

from app.core.database import Base


class UserPersonalizationConsent(Base):
    """사용자별 개인화 동의 상태 (1:1)"""

    __tablename__ = "user_personalization_consents"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    consent_status = Column(String(20), nullable=False, default="pending")
    consented_at = Column(TIMESTAMP, nullable=True)
    declined_at = Column(TIMESTAMP, nullable=True)
    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user = relationship("User", back_populates="personalization_consent")

