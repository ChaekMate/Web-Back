"""
인증 관련 유틸리티
JWT 토큰 검증 및 현재 사용자 정보 추출
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from sqlalchemy.orm import Session
from typing import Optional

from app.core.config import settings
from app.core.admin import apply_super_admin_flag
from app.core.database import get_db
from app.models.user import User

# HTTP Bearer 토큰 스키마
security = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    """
    현재 인증된 사용자 정보 반환
    
    JWT 토큰을 검증하고 해당 사용자를 반환합니다.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise credentials_exception
    
    try:
        # JWT 토큰에서 Bearer 제거
        token = credentials.credentials
        
        # 토큰 디코딩
        payload = jwt.decode(
            token, 
            settings.SECRET_KEY, 
            algorithms=[settings.ALGORITHM]
        )
        
        email: str = payload.get("sub")
        if email is None:
            raise credentials_exception
            
    except JWTError as e:
        print(f"❌ JWT 검증 실패: {e}")
        raise credentials_exception
    
    # 데이터베이스에서 사용자 조회
    user = db.query(User).filter(User.email == email).first()
    
    if user is None:
        raise credentials_exception
    
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user"
        )
    
    return apply_super_admin_flag(user)


def get_current_user_optional(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db)
) -> Optional[User]:
    """
    현재 사용자 정보 반환 (선택적)
    
    인증되지 않은 경우 None을 반환합니다.
    """
    if credentials is None:
        return None
    
    try:
        return get_current_user(credentials, db)
    except HTTPException:
        return None
    
def require_admin(current_user: User = Depends(get_current_user)) -> User:
    """
    관리자 권한 확인
    
    Args:
        current_user: 현재 로그인한 사용자
        
    Returns:
        User: 관리자 사용자 객체
        
    Raises:
        HTTPException: 관리자가 아닌 경우 403 에러
    """
    current_user = apply_super_admin_flag(current_user)
    if not current_user or not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="관리자 권한이 필요합니다."
        )
    return current_user
