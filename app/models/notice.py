"""
공지사항 모델
관리자만 작성, 수정, 삭제 가능
"""
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Boolean, Enum as SQLEnum, TIMESTAMP
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from datetime import datetime
import enum

from app.core.database import Base


class NoticeType(str, enum.Enum):
    """공지사항 유형"""
    IMPORTANT = "important"      # important → IMPORTANT
    NOTICE = "notice"            # notice → NOTICE
    UPDATE = "update"            # update → UPDATE
    EVENT = "event"              # event → EVENT
    MAINTENANCE = "maintenance"  # maintenance → MAINTENANCE


class Notice(Base):
    """공지사항 테이블"""
    __tablename__ = "notices"

    id = Column(Integer, primary_key=True, index=True)
    
    # 작성자 (관리자)
    author_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    
    # 공지사항 내용
    type = Column(SQLEnum(NoticeType), default=NoticeType.NOTICE, nullable=False)  # .notice → .NOTICE
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    
    # 게시 여부
    is_published = Column(Boolean, default=True, nullable=False)
    
    # 조회수
    view_count = Column(Integer, default=0, nullable=False)
    
    # 타임스탬프
    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # 관계
    author = relationship("User", backref="notices")

    def __repr__(self):
        return f"<Notice {self.id}: {self.title}>"