"""
데이터베이스 설정 및 세션 관리
SQLAlchemy + PostgreSQL
"""

from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker
from app.core.config import settings

# SQLAlchemy 엔진 생성
engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    echo=settings.DEBUG,
)

# 세션 로컬 생성
SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)

# Base 클래스 (모든 모델의 부모)
Base = declarative_base()


# 의존성 주입용 DB 세션
def get_db():
    """
    데이터베이스 세션 생성 및 종료
    FastAPI Depends에서 사용
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# 데이터베이스 초기화 함수
def init_db():
    """
    데이터베이스 테이블 생성
    """
    # 모든 모델 import (테이블 생성을 위해)
    from app.models import (  # noqa: F401
        Book,
        Category,
        Inquiry,
        MyPageSetting,
        MyPageProfile,
        Notice,
        RecommendationHistory,
        SentenceComment,
        SentencePost,
        SentencePostImage,
        SentenceUserAction,
        AIDiscussionSession,
        CuratorPickSnapshot,
        RecommendationFailureCase,
        BookReview,
        BookReviewHelpfulVote,
        BookReviewComment,
        ContentReport,
        UserTasteProfile,
        UserPersonalizationConsent,
        UserPhoneNumber,
        Notification,
        User,
        UserFollow,
        Wishlist,
        BetaSurvey,
        BetaAccessCode,
        AdminMemo,
        AdminMemoComment,
        AuditLog,
    )

    # 테이블 생성
    Base.metadata.create_all(bind=engine)

    _ensure_mypage_profile_columns()
    _ensure_user_nickname_column()
    _ensure_beta_access_code_columns()
    _ensure_notification_enum_values()


def _ensure_mypage_profile_columns() -> None:
    """
    mypage_profiles 추가 컬럼을 기존 DB에 보강.
    """
    if not settings.DATABASE_URL.startswith("postgresql"):
        return

    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            birth_exists = conn.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_name = 'mypage_profiles'
                          AND column_name = 'birth_date'
                    )
                    """
                )
            ).scalar()
            if not birth_exists:
                conn.execute(text("ALTER TABLE mypage_profiles ADD COLUMN birth_date DATE"))

            gender_exists = conn.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_name = 'mypage_profiles'
                          AND column_name = 'gender'
                    )
                    """
                )
            ).scalar()
            if not gender_exists:
                conn.execute(text("ALTER TABLE mypage_profiles ADD COLUMN gender VARCHAR(20)"))
    except Exception as error:
        print(f"⚠️ mypage_profiles 컬럼 보강 실패: {error}")


def _ensure_user_nickname_column() -> None:
    """
    users.nickname 컬럼이 누락된 기존 DB를 보강.
    """
    if not settings.DATABASE_URL.startswith("postgresql"):
        return

    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            exists = conn.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_name = 'users'
                          AND column_name = 'nickname'
                    )
                    """
                )
            ).scalar()
            if exists:
                return

            conn.execute(text("ALTER TABLE users ADD COLUMN nickname VARCHAR(100)"))
    except Exception as error:
        print(f"⚠️ users.nickname 컬럼 보강 실패: {error}")


def _ensure_beta_access_code_columns() -> None:
    """
    beta_access_codes 계정 귀속 컬럼을 기존 DB에 보강.
    """
    if not settings.DATABASE_URL.startswith("postgresql"):
        return

    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            assigned_user_exists = conn.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_name = 'beta_access_codes'
                          AND column_name = 'assigned_user_id'
                    )
                    """
                )
            ).scalar()
            if not assigned_user_exists:
                conn.execute(text("ALTER TABLE beta_access_codes ADD COLUMN assigned_user_id INTEGER"))
                conn.execute(
                    text(
                        """
                        DO $$
                        BEGIN
                            IF NOT EXISTS (
                                SELECT 1
                                FROM information_schema.table_constraints
                                WHERE table_name = 'beta_access_codes'
                                  AND constraint_name = 'beta_access_codes_assigned_user_id_fkey'
                            ) THEN
                                ALTER TABLE beta_access_codes
                                ADD CONSTRAINT beta_access_codes_assigned_user_id_fkey
                                FOREIGN KEY (assigned_user_id) REFERENCES users(id) ON DELETE SET NULL;
                            END IF;
                        END
                        $$;
                        """
                    )
                )

            assigned_at_exists = conn.execute(
                text(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_name = 'beta_access_codes'
                          AND column_name = 'assigned_at'
                    )
                    """
                )
            ).scalar()
            if not assigned_at_exists:
                conn.execute(text("ALTER TABLE beta_access_codes ADD COLUMN assigned_at TIMESTAMP"))
    except Exception as error:
        print(f"⚠️ beta_access_codes 컬럼 보강 실패: {error}")


def _ensure_notification_enum_values() -> None:
    """
    PostgreSQL enum(notificationtype)에 신규 알림 타입이 누락된 경우 보강.
    """
    if not settings.DATABASE_URL.startswith("postgresql"):
        return

    from app.models.notification import NotificationType

    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            exists = conn.execute(
                text("SELECT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'notificationtype')")
            ).scalar()
            if not exists:
                return

            for item in NotificationType:
                safe_value = item.value.replace("'", "''")
                conn.execute(text(f"ALTER TYPE notificationtype ADD VALUE IF NOT EXISTS '{safe_value}'"))
    except Exception as error:
        print(f"⚠️ notificationtype enum 보강 실패: {error}")
