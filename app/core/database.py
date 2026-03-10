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
    _ensure_book_commercial_columns()
    _drop_unused_book_metadata()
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


def _ensure_book_commercial_columns() -> None:
    """
    books 상업형 메타데이터/AI 보강 컬럼을 기존 DB에 보강.
    """
    if not settings.DATABASE_URL.startswith("postgresql"):
        return

    columns = {
        "source_name": "VARCHAR(50)",
        "metadata_synced_at": "TIMESTAMP",
        "ai_description_summary": "TEXT",
        "ai_generated_at": "TIMESTAMP",
        "ai_provider": "VARCHAR(50)",
        "ai_model": "VARCHAR(120)",
    }

    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            for column_name, column_type in columns.items():
                exists = conn.execute(
                    text(
                        f"""
                        SELECT EXISTS (
                            SELECT 1
                            FROM information_schema.columns
                            WHERE table_name = 'books'
                              AND column_name = '{column_name}'
                        )
                        """
                    )
                ).scalar()
                if exists:
                    continue
                conn.execute(text(f"ALTER TABLE books ADD COLUMN {column_name} {column_type}"))
    except Exception as error:
        print(f"⚠️ books 상업형 메타데이터 컬럼 보강 실패: {error}")


def _drop_unused_book_metadata() -> None:
    """
    네이버 단일 소스 전환 후 더 이상 사용하지 않는 도서 메타데이터 구조를 제거.
    """
    if not settings.DATABASE_URL.startswith("postgresql"):
        return

    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            for column_name in ("author_intro", "toc_raw", "ai_author_intro", "ai_toc"):
                conn.execute(text(f"ALTER TABLE books DROP COLUMN IF EXISTS {column_name}"))

            conn.execute(text("DROP TABLE IF EXISTS book_source_records CASCADE"))
            conn.execute(text("DROP TABLE IF EXISTS book_ranking_items CASCADE"))
            conn.execute(text("DROP TABLE IF EXISTS book_ranking_snapshots CASCADE"))
    except Exception as error:
        print(f"⚠️ 미사용 도서 메타데이터 정리 실패: {error}")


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
