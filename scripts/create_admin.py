"""
관리자 계정 생성 스크립트
Backend 디렉토리에서 실행: python scripts/create_admin.py
"""
import sys
import os

# Backend 디렉토리를 Python 경로에 추가
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy.orm import Session
from app.core.database import SessionLocal, engine, Base
from app.models.user import User
from passlib.context import CryptContext

# 비밀번호 해싱
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def get_password_hash(password: str) -> str:
    """비밀번호 해싱"""
    return pwd_context.hash(password)


def create_admin_user(
    email: str = "admin@test.com",
    password: str = "123123",  # 실제로는 더 강력한 비밀번호 사용
    name: str = "관리자"
):
    """
    관리자 계정 생성
    
    사용법:
    python scripts/create_admin.py
    """
    # 테이블 생성 (없는 경우)
    Base.metadata.create_all(bind=engine)
    
    db = SessionLocal()
    try:
        # 이미 존재하는지 확인
        existing_admin = db.query(User).filter(User.email == email).first()
        if existing_admin:
            print(f"❌ 이미 존재하는 이메일입니다: {email}")
            
            # 관리자 권한 부여 여부 확인
            if not existing_admin.is_admin:
                existing_admin.is_admin = True
                db.commit()
                print(f"✅ 기존 사용자에게 관리자 권한을 부여했습니다: {email}")
            else:
                print(f"✅ 이미 관리자 권한이 있습니다: {email}")
            return
        
        # 관리자 계정 생성
        admin_user = User(
            email=email,
            hashed_password=get_password_hash(password),
            name=name,
            is_admin=True
        )
        
        db.add(admin_user)
        db.commit()
        db.refresh(admin_user)
        
        print("=" * 50)
        print("✅ 관리자 계정이 생성되었습니다!")
        print("=" * 50)
        print(f"이메일: {email}")
        print(f"비밀번호: {password}")
        print(f"이름: {name}")
        print(f"관리자 권한: {admin_user.is_admin}")
        print("=" * 50)
        print("⚠️  보안을 위해 비밀번호를 변경해주세요!")
        print("=" * 50)
        
    except Exception as e:
        db.rollback()
        print(f"❌ 오류 발생: {e}")
        raise
    finally:
        db.close()


def create_multiple_admins():
    """여러 관리자 계정 생성"""
    admins = [
        {
            "email": "admin@chaekmate.com",
            "password": "SecurePassword123!@#",
            "name": "메인 관리자"
        },
        {
            "email": "cs@chaekmate.com",
            "password": "CSPassword123!@#",
            "name": "고객센터 관리자"
        }
    ]
    
    for admin in admins:
        create_admin_user(**admin)
        print()


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="ChaekMate 관리자 계정 생성")
    parser.add_argument("--email", type=str, default="admin@chaekmate.com", help="관리자 이메일")
    parser.add_argument("--password", type=str, default="admin123!@#", help="관리자 비밀번호")
    parser.add_argument("--name", type=str, default="관리자", help="관리자 이름")
    parser.add_argument("--multiple", action="store_true", help="여러 관리자 생성")
    
    args = parser.parse_args()
    
    if args.multiple:
        create_multiple_admins()
    else:
        create_admin_user(
            email=args.email,
            password=args.password,
            name=args.name
        )