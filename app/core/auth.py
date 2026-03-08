"""
인증 및 권한 체크 의존성
"""

from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from jwt import PyJWTError as JWTError
from sqlalchemy.orm import Session

from app.core.admin import apply_super_admin_flag
from app.core.config import settings
from app.core.database import get_db
from app.core.security import decode_token, get_request_access_token
from app.models.user import User


def _resolve_requested_tenant(request: Request) -> str:
    header_value = (request.headers.get(settings.TENANT_HEADER_NAME) or "").strip()
    return header_value or settings.DEFAULT_TENANT_ID


def _resolve_token_payload(request: Request) -> dict:
    token = get_request_access_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="인증 정보를 확인할 수 없습니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = decode_token(token, expected_token_type="access")
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="인증 정보를 확인할 수 없습니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_tenant = str(payload.get("tenant_id") or settings.DEFAULT_TENANT_ID)
    requested_tenant = _resolve_requested_tenant(request)
    if token_tenant != requested_tenant:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="테넌트 접근 권한이 없습니다.",
        )

    request.state.tenant_id = token_tenant
    request.state.auth_subject = payload.get("sub")
    request.state.auth_method = "bearer" if request.headers.get("Authorization") else "cookie"
    return payload


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    payload = _resolve_token_payload(request)
    email = payload.get("sub")
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="인증 정보를 확인할 수 없습니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.query(User).filter(User.email == email).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="인증 정보를 확인할 수 없습니다.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="비활성화된 계정입니다.",
        )

    user = apply_super_admin_flag(user)
    request.state.user_id = int(user.id)
    request.state.user_email = user.email
    request.state.user_role = "admin" if user.is_admin else "user"
    return user


def get_current_user_optional(
    request: Request,
    db: Session = Depends(get_db),
) -> Optional[User]:
    try:
        return get_current_user(request, db)
    except HTTPException:
        return None


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    current_user = apply_super_admin_flag(current_user)
    if not current_user or not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="관리자 권한이 필요합니다.",
        )
    return current_user


def require_resource_owner_or_admin(owner_user_id: int, current_user: User) -> None:
    current_user = apply_super_admin_flag(current_user)
    if current_user.is_admin:
        return
    if int(current_user.id) != int(owner_user_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="해당 리소스에 접근할 권한이 없습니다.",
        )
