"""
고객센터 문의 모델
로그인한 사용자가 문의를 남기고, 관리자가 답변하는 시스템
"""
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Enum as SQLEnum, TIMESTAMP
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from datetime import datetime
import enum

from app.core.database import Base


class InquiryStatus(str, enum.Enum):
    """문의 상태"""
    pending = "pending"  # 답변 대기
    completed = "completed"  # 답변 완료


class InquiryCategory(str, enum.Enum):
    """문의 유형"""
    ai = "ai"  # AI 기능
    purchase = "purchase"  # 도서 구매/가격
    sns = "sns"  # 문장 SNS
    account = "account"  # 계정/로그인
    bug = "bug"  # 오류 신고
    suggestion = "suggestion"  # 서비스 개선 제안
    etc = "etc"  # 기타


class Inquiry(Base):
    """문의 테이블"""
    __tablename__ = "inquiries"

    id = Column(Integer, primary_key=True, index=True)
    
    # 문의자 정보
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    
    # 문의 내용
    category = Column(SQLEnum(InquiryCategory), nullable=False)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    
    # 상태
    status = Column(
        SQLEnum(InquiryStatus), 
        default=InquiryStatus.pending, 
        nullable=False
    )
    
    # 답변 내용 (✅ 수정)
    admin_reply = Column(Text, nullable=True)  # answer → admin_reply
    replied_at = Column(DateTime, nullable=True)  # answered_at → replied_at
    
    # 타임스탬프
    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    updated_at = Column(TIMESTAMP, server_default=func.now(), onupdate=func.now(), nullable=False)
    
    # 관계 (✅ answered_by 제거)
    user = relationship("User", foreign_keys=[user_id], backref="inquiries")

    def __repr__(self):
        return f"<Inquiry {self.id}: {self.title}>"