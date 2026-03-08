"""인증 관련 스키마"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class RefreshTokenRequest(BaseModel):
    """리프레시 토큰 갱신 요청"""

    refresh_token: str | None = None


class UserResponse(BaseModel):
    """사용자 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    name: str
    is_admin: bool
    created_at: datetime


class TokenResponse(BaseModel):
    """토큰 응답"""

    success: bool
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str = "bearer"
    is_new_user: bool = False


class MessageResponse(BaseModel):
    """단순 성공/메시지 응답"""

    success: bool = True
    message: str
