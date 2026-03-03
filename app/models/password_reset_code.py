"""
비밀번호 재설정 인증 코드 모델
"""

from sqlalchemy import Boolean, Column, Integer, String, TIMESTAMP
from sqlalchemy.sql import func

from app.core.database import Base


class PasswordResetCode(Base):
    """이메일 기반 비밀번호 재설정 인증 코드"""

    __tablename__ = "password_reset_codes"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    email = Column(String(255), index=True, nullable=False)
    code_hash = Column(String(128), nullable=False)
    expires_at = Column(TIMESTAMP, nullable=False, index=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    is_used = Column(Boolean, nullable=False, default=False)
    used_at = Column(TIMESTAMP, nullable=True)
    created_at = Column(TIMESTAMP, server_default=func.now(), nullable=False)
    updated_at = Column(
        TIMESTAMP,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
