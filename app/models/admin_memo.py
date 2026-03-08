from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, Text
from sqlalchemy.orm import relationship

from app.core.database import Base


class AdminMemo(Base):
    __tablename__ = "admin_memos"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    author_user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    author = relationship("User")
    comments = relationship(
        "AdminMemoComment",
        back_populates="memo",
        cascade="all, delete-orphan",
        order_by="AdminMemoComment.created_at.asc()",
    )
