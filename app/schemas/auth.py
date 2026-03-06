"""
인증 관련 스키마
"""

import re
from pydantic import BaseModel, EmailStr, Field, field_validator
from datetime import datetime
from typing import Optional


class SignupRequest(BaseModel):
    """회원가입 요청"""
    email: EmailStr
    password: str = Field(..., min_length=8)
    name: str
    phone: str = Field(..., min_length=10, max_length=20)
    agree_terms: bool = True
    agree_privacy: bool = True
    agree_marketing: bool = False

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        normalized = re.sub(r"\D", "", str(value or ""))
        if not re.match(r"^01[0-9]\d{7,8}$", normalized):
            raise ValueError("휴대폰 번호 형식이 올바르지 않습니다.")
        return normalized


class LoginRequest(BaseModel):
    """로그인 요청"""
    email: EmailStr
    password: str


class RefreshTokenRequest(BaseModel):
    """리프레시 토큰 갱신 요청"""
    refresh_token: str


class UserResponse(BaseModel):
    """사용자 응답"""
    id: int
    email: str
    name: str
    is_admin: bool
    created_at: datetime
    
    class Config:
        from_attributes = True


class SignupResponse(BaseModel):
    """회원가입 응답"""
    success: bool
    message: str
    user: UserResponse
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class TokenResponse(BaseModel):
    """토큰 응답"""
    success: bool
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    is_new_user: bool = False


class PasswordResetRequest(BaseModel):
    """비밀번호 재설정 인증번호 요청 (SMS)"""

    phone: str = Field(..., min_length=10, max_length=20)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        normalized = re.sub(r"\D", "", str(value or ""))
        if not re.match(r"^01[0-9]\d{7,8}$", normalized):
            raise ValueError("휴대폰 번호 형식이 올바르지 않습니다.")
        return normalized


class PasswordResetRequestResponse(BaseModel):
    """비밀번호 재설정 인증번호 요청 응답"""

    success: bool = True
    message: str
    retry_after_seconds: int = 0
    debug_code: Optional[str] = None


class PasswordResetVerifyRequest(BaseModel):
    """비밀번호 재설정 인증번호 검증 요청 (SMS)"""

    phone: str = Field(..., min_length=10, max_length=20)
    code: str = Field(..., min_length=6, max_length=6)

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        normalized = re.sub(r"\D", "", str(value or ""))
        if not re.match(r"^01[0-9]\d{7,8}$", normalized):
            raise ValueError("휴대폰 번호 형식이 올바르지 않습니다.")
        return normalized

    @field_validator("code")
    @classmethod
    def validate_code(cls, value: str) -> str:
        normalized = "".join(char for char in value if char.isdigit())
        if len(normalized) != 6:
            raise ValueError("인증번호는 6자리 숫자여야 합니다.")
        return normalized


class PasswordResetVerifyResponse(BaseModel):
    """비밀번호 재설정 인증번호 검증 응답"""

    success: bool = True
    message: str
    reset_token: str


class PasswordResetConfirmRequest(BaseModel):
    """비밀번호 재설정 최종 변경 요청"""

    reset_token: str
    new_password: str = Field(..., min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_password_strength(cls, value: str) -> str:
        if not re.search(r"[A-Za-z]", value):
            raise ValueError("비밀번호에 영문자를 포함해야 합니다.")
        if not re.search(r"\d", value):
            raise ValueError("비밀번호에 숫자를 포함해야 합니다.")
        if not re.search(r"[^A-Za-z0-9]", value):
            raise ValueError("비밀번호에 특수문자를 포함해야 합니다.")
        return value


class MessageResponse(BaseModel):
    """단순 성공/메시지 응답"""

    success: bool = True
    message: str
