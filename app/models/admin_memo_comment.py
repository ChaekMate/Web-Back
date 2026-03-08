from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import relationship

from app.core.database import Base


class AdminMemoComment(Base):
    __tablename__ = "admin_memo_comments"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    memo_id = Column(Integer, ForeignKey("admin_memos.id", ondelete="CASCADE"), nullable=False, index=True)
    author_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    memo = relationship("AdminMemo", back_populates="comments")
    author = relationship("User")
