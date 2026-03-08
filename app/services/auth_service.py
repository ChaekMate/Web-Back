"""
인증 관련 비즈니스 로직 (OAuth 포함)
"""

from sqlalchemy.orm import Session
from app.models.user import User
from app.core.security import get_password_hash, verify_password
from datetime import datetime


class AuthService:
    """인증 관련 비즈니스 로직"""
    
    @staticmethod
    def create_user(db: Session, email: str, password: str, name: str) -> User:
        """
        새 사용자 생성
        
        Args:
            db: 데이터베이스 세션
            email: 이메일
            password: 비밀번호 (평문)
            name: 이름
            
        Returns:
            생성된 User 객체
        """
        hashed_password = get_password_hash(password)
        
        user = User(
            email=email.lower(),
            hashed_password=hashed_password,
            name=name
        )
        
        db.add(user)
        db.commit()
        db.refresh(user)
        
        return user
    
    @staticmethod
    def authenticate_user(db: Session, email: str, password: str) -> User:
        """
        사용자 인증
        
        Args:
            db: 데이터베이스 세션
            email: 이메일
            password: 비밀번호 (평문)
            
        Returns:
            인증된 User 객체 또는 None
        """
        user = db.query(User).filter(User.email == email.lower()).first()
        
        if not user:
            return None
        
        if not verify_password(password, user.hashed_password):
            return None
        
        return user
    
    @staticmethod
    def get_user_by_email(db: Session, email: str) -> User:
        """
        이메일로 사용자 조회
        
        Args:
            db: 데이터베이스 세션
            email: 이메일
            
        Returns:
            User 객체 또는 None
        """
        return db.query(User).filter(User.email == email.lower()).first()
    
    @staticmethod
    def check_email_exists(db: Session, email: str) -> bool:
        """
        이메일 중복 확인
        
        Args:
            db: 데이터베이스 세션
            email: 확인할 이메일
            
        Returns:
            True: 이메일 존재, False: 사용 가능
        """
        user = db.query(User).filter(User.email == email.lower()).first()
        return user is not None
    
    # ==================== OAuth 메서드 추가 ====================
    
    @staticmethod
    def get_or_create_oauth_user(
        db: Session,
        email: str,
        name: str,
        nickname: str | None,
        oauth_provider: str,
        oauth_id: str
    ) -> tuple[User, bool]:
        """
        OAuth 사용자 조회 또는 생성
        
        Args:
            db: 데이터베이스 세션
            email: 이메일 주소
            name: 사용자 이름
            oauth_provider: OAuth 제공자 (google, kakao, naver)
            oauth_id: OAuth 제공자의 사용자 ID
        
        Returns:
            User: 사용자 객체
        """
        # 0. OAuth provider + oauth_id 기준으로 기존 사용자 확인 (우선)
        oauth_user = (
            db.query(User)
            .filter(
                User.oauth_provider == oauth_provider,
                User.oauth_id == oauth_id,
            )
            .first()
        )
        if oauth_user:
            updated = False
            if nickname and oauth_user.nickname != nickname:
                oauth_user.nickname = nickname
                updated = True
            if updated:
                db.commit()
                db.refresh(oauth_user)
            print(f"✅ 기존 OAuth 사용자 로그인: {oauth_provider}/{oauth_id}")
            return oauth_user, False

        # 1. 이메일로 기존 사용자 확인
        user = db.query(User).filter(User.email == email.lower()).first()
        
        if user:
            # 기존 사용자가 있으면 OAuth 정보 업데이트
            if not user.oauth_provider:
                user.oauth_provider = oauth_provider
                user.oauth_id = oauth_id
                print(f"✅ 기존 사용자에 OAuth 정보 추가: {email}")
            if nickname and user.nickname != nickname:
                user.nickname = nickname
            if not user.nickname and name:
                user.nickname = name
            if not user.name and name:
                user.name = name
            if not user.oauth_provider or nickname:
                db.commit()
                db.refresh(user)
            else:
                print(f"✅ 기존 OAuth 사용자 로그인: {email}")
            
            return user, False
        
        # 2. 새 사용자 생성
        # OAuth 사용자는 비밀번호가 없으므로 임의의 해시 생성
        new_user = User(
            email=email.lower(),
            name=name,
            nickname=nickname or name,
            oauth_provider=oauth_provider,
            oauth_id=oauth_id,
            hashed_password=get_password_hash(f"oauth_{oauth_provider}_{oauth_id}"),
            created_at=datetime.utcnow()
        )
        
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        
        print(f"✅ 새 OAuth 사용자 생성: {email} ({oauth_provider})")
        
        return new_user, True
