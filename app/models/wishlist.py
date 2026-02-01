"""
위시리스트 모델
"""

from sqlalchemy import Column, Integer, ForeignKey, DateTime, UniqueConstraint
from sqlalchemy.orm import relationship
from app.core.database import Base
from datetime import datetime


class Wishlist(Base):
    """위시리스트 모델 - User와 Book 간의 다대다 관계"""

    __tablename__ = "wishlists"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    book_id = Column(Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    # 관계 설정
    user = relationship("User", back_populates="wishlists")
    book = relationship("Book")

    # 유니크 제약조건 (같은 사용자가 같은 책을 중복으로 추가할 수 없음)
    __table_args__ = (
        UniqueConstraint('user_id', 'book_id', name='unique_user_book_wishlist'),
    )

    def __repr__(self):
        return f"<Wishlist(id={self.id}, user_id={self.user_id}, book_id={self.book_id})>"