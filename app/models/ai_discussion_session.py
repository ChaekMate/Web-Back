"""
AI 도서 토론 세션 모델

- discussion_id 기준으로 세션을 식별
- 컨텍스트/대화 히스토리를 JSON 문자열로 저장
"""

from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text

from app.core.database import Base


class AIDiscussionSession(Base):
    """AI 토론 세션 저장 테이블"""

    __tablename__ = "ai_discussion_sessions"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    discussion_id = Column(String(64), unique=True, index=True, nullable=False)

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    book_id = Column(Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True)
    topic = Column(String(300), nullable=False)

    context_chunks = Column(Text, nullable=False, default="[]")
    context_sources = Column(Text, nullable=False, default="[]")
    conversation_history = Column(Text, nullable=False, default="[]")

    turn_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False, index=True)

    def __repr__(self):
        return f"<AIDiscussionSession(id={self.id}, discussion_id={self.discussion_id}, user_id={self.user_id})>"
