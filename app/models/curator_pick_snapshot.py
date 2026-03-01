"""
큐레이터 추천 스냅샷 캐시 모델
"""

from sqlalchemy import Column, Integer, String, Text, TIMESTAMP
from sqlalchemy.sql import func

from app.core.database import Base


class CuratorPickSnapshot(Base):
    """추천 페이지 큐레이터 추천 결과 캐시(6시간 TTL)"""

    __tablename__ = "curator_pick_snapshots"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    cache_key = Column(String(120), unique=True, index=True, nullable=False)
    limit = Column(Integer, nullable=False, default=3)
    payload_json = Column(Text, nullable=False)
    ai_provider = Column(String(50), nullable=True)
    ai_model = Column(String(120), nullable=True)
    generated_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    expires_at = Column(TIMESTAMP, nullable=False, index=True)
    created_at = Column(TIMESTAMP, server_default=func.now())
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now())

