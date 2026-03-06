"""
베타 설문 응답 모델
"""

from sqlalchemy import Column, Integer, String, Text, ForeignKey, Enum as SQLEnum, TIMESTAMP
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum

from app.core.database import Base


class BetaSurveyUsageLevel(str, enum.Enum):
    daily = "daily"
    weekly = "weekly"
    first = "first"


class BetaSurvey(Base):
    __tablename__ = "beta_surveys"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    nickname = Column(String(100), nullable=False)
    usage_level = Column(SQLEnum(BetaSurveyUsageLevel), nullable=False, index=True)
    satisfaction = Column(Integer, nullable=False)
    opinion = Column(Text, nullable=False)
    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False, index=True)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now(), nullable=False)

    user = relationship("User", backref="beta_surveys")

