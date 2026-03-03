import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from pydantic_settings import BaseSettings
from typing import Optional

# .env 로드
env_path = Path(__file__).parent.parent.parent / ".env"
load_dotenv(env_path)
print(f"📝 [config] .env 로드: {env_path}")


class Settings:
    """애플리케이션 설정"""

    # ==================== 기본 설정 ====================
    PROJECT_NAME: str = "ChaekMate API"
    VERSION: str = "1.0.0"
    DEBUG: bool = os.getenv("DEBUG", "False").lower() in ("true", "1", "yes")
    API_V1_PREFIX: str = "/api/v1"

    # ==================== 서버 설정 ====================
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8000"))

    # ==================== 데이터베이스 ====================
    DATABASE_URL: str = os.getenv("DATABASE_URL", "")

    # Google OAuth
    GOOGLE_CLIENT_ID: Optional[str] = os.getenv("GOOGLE_CLIENT_ID")
    GOOGLE_CLIENT_SECRET: Optional[str] = os.getenv("GOOGLE_CLIENT_SECRET")
    GOOGLE_REDIRECT_URI: str = os.getenv(
        "GOOGLE_REDIRECT_URI", "http://localhost:8000/api/v1/auth/google/callback"
    )

    # Kakao OAuth
    KAKAO_CLIENT_ID: Optional[str] = os.getenv("KAKAO_CLIENT_ID")
    KAKAO_CLIENT_SECRET: Optional[str] = os.getenv("KAKAO_CLIENT_SECRET")
    KAKAO_REDIRECT_URI: str = os.getenv(
        "KAKAO_REDIRECT_URI", "http://localhost:8000/api/v1/auth/kakao/callback"
    )

    # Naver OAuth (로그인용)
    NAVER_LOGIN_CLIENT_ID: Optional[str] = os.getenv("NAVER_LOGIN_CLIENT_ID")
    NAVER_LOGIN_CLIENT_SECRET: Optional[str] = os.getenv("NAVER_LOGIN_CLIENT_SECRET")
    NAVER_LOGIN_REDIRECT_URI: str = os.getenv(
        "NAVER_LOGIN_REDIRECT_URI", "http://localhost:8000/api/v1/auth/naver/callback"
    )

    class Config:
        env_file = ".env"
        case_sensitive = True

    # ==================== 프론트엔드 설정 ====================
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "http://localhost:3000")

    # ==================== 외부 API ====================
    # Naver Books API
    NAVER_CLIENT_ID: str = os.getenv("NAVER_CLIENT_ID", "")
    NAVER_CLIENT_SECRET: str = os.getenv("NAVER_CLIENT_SECRET", "")

    # Google Gemini API
    GOOGLE_API_KEY: str = os.getenv("GOOGLE_API_KEY", "")

    # ==================== CORS 설정 ====================
    CORS_ORIGINS: list = [
        "http://localhost:3000",
        "http://localhost:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:5173",
    ]

    # ==================== 보안 설정 ====================
    SECRET_KEY: str = os.getenv(
        "SECRET_KEY", "your-secret-key-change-this-in-production"
    )
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7  # ✅ 추가됨
    PASSWORD_RESET_CODE_EXPIRE_MINUTES: int = int(
        os.getenv("PASSWORD_RESET_CODE_EXPIRE_MINUTES", "5")
    )
    PASSWORD_RESET_TOKEN_EXPIRE_MINUTES: int = int(
        os.getenv("PASSWORD_RESET_TOKEN_EXPIRE_MINUTES", "10")
    )
    PASSWORD_RESET_MAX_ATTEMPTS: int = int(
        os.getenv("PASSWORD_RESET_MAX_ATTEMPTS", "5")
    )
    PASSWORD_RESET_RESEND_COOLDOWN_SECONDS: int = int(
        os.getenv("PASSWORD_RESET_RESEND_COOLDOWN_SECONDS", "60")
    )

    # ==================== 이메일(SMTP) 설정 ====================
    SMTP_HOST: str = os.getenv("SMTP_HOST", "")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USERNAME: str = os.getenv("SMTP_USERNAME", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM_EMAIL: str = os.getenv("SMTP_FROM_EMAIL", "")
    SMTP_FROM_NAME: str = os.getenv("SMTP_FROM_NAME", "ChaekMate")
    SMTP_USE_TLS: bool = os.getenv("SMTP_USE_TLS", "True").lower() in (
        "true",
        "1",
        "yes",
    )
    SMTP_USE_SSL: bool = os.getenv("SMTP_USE_SSL", "False").lower() in (
        "true",
        "1",
        "yes",
    )

    # ==================== SMS 설정 ====================
    SMS_PROVIDER: str = os.getenv("SMS_PROVIDER", "mock")

    # ==================== AI Curator 설정 ====================
    AI_CURATOR_PATH: str = os.getenv(
        "AI_CURATOR_PATH",
        str(Path(__file__).parent.parent.parent.parent / "AI" / "curator"),
    )

    # ==================== 파일 업로드 설정 ====================
    UPLOAD_DIR: str = os.getenv("UPLOAD_DIR", "uploads")
    MAX_UPLOAD_SIZE: int = 10 * 1024 * 1024  # 10MB

    # ==================== 페이징 설정 ====================
    DEFAULT_PAGE_SIZE: int = 20
    MAX_PAGE_SIZE: int = 100


settings = Settings()

# ==================== 설정 확인 로그 ====================
db_url = settings.DATABASE_URL[:30] if settings.DATABASE_URL else "None"
print(f"🔍 DATABASE_URL 로드됨: {db_url}...")
print(f"🔍 DEBUG 모드: {settings.DEBUG}")
print(f"🔍 API PREFIX: {settings.API_V1_PREFIX}")

# ==================== Curator AI Service 초기화 ====================
curator_service = None

try:
    # AI 경로 확인
    ai_path = Path(settings.AI_CURATOR_PATH)
    print(f"🔍 AI Curator 경로: {ai_path}")
    print(f"🔍 경로 존재: {ai_path.exists()}")

    if ai_path.exists():
        # sys.path에 추가
        if str(ai_path) not in sys.path:
            sys.path.insert(0, str(ai_path))

        # gemini_service 임포트
        from gemini_service import CuratorAIService

        curator_service = CuratorAIService()
        print("✅ Curator AI 로드 성공")
    else:
        print(f"⚠️ AI Curator 경로를 찾을 수 없음: {ai_path}")
        raise FileNotFoundError(f"AI Curator path not found: {ai_path}")

except Exception as e:
    print(f"❌ Curator AI 로드 실패: {e}")

    # 폴백: 더미 서비스 생성
    class DummyCuratorService:
        """폴백용 더미 큐레이터 서비스"""

        def __init__(self):
            self.enabled = False
            print("⚠️ Curator AI를 사용할 수 없어 더미 서비스를 초기화합니다.")

        def generate_comment_for_book(self, book: dict) -> dict:
            """단일 도서에 대한 더미 큐레이터 추천"""
            fallback_curators = [
                {"name": "김서연", "specialty": "문학 전문", "avatar": "김"},
                {"name": "이준호", "specialty": "자기계발 전문", "avatar": "이"},
                {"name": "박민지", "specialty": "인문 전문", "avatar": "박"},
                {"name": "최지훈", "specialty": "경영·경제 전문", "avatar": "최"},
                {"name": "정수아", "specialty": "소설 전문", "avatar": "정"},
            ]

            import random

            curator = random.choice(fallback_curators)

            theme_comments = {
                "work": "업무 효율을 높이고 커리어를 성장시키는 실용적인 인사이트가 가득합니다. 실전에 바로 적용할 수 있는 구체적인 방법론이 인상적입니다.",
                "healing": "지친 마음에 따뜻한 위로를 건네는 책입니다. 일상의 소소한 행복을 다시 느낄 수 있게 해줍니다.",
                "growth": "더 나은 나를 만들고 싶은 모든 분들께 추천합니다. 성장을 위한 구체적이고 실천 가능한 방법들을 제시합니다.",
                "goals": "목표를 현실로 만드는 구체적인 실행 전략을 배울 수 있습니다. 동기부여와 함께 실천력을 높여줍니다.",
            }

            theme = book.get("theme", "growth")
            comment = theme_comments.get(theme, theme_comments["growth"])

            return {
                "curator_name": curator["name"],
                "curator_specialty": curator["specialty"],
                "curator_avatar": curator["avatar"],
                "comment": comment,
            }

        def generate_comments_for_books(self, books: list) -> list:
            """여러 도서에 대한 더미 큐레이터 추천"""
            fallback_curators = [
                {"name": "김서연", "specialty": "문학 전문", "avatar": "김"},
                {"name": "이준호", "specialty": "자기계발 전문", "avatar": "이"},
                {"name": "박민지", "specialty": "인문 전문", "avatar": "박"},
                {"name": "최지훈", "specialty": "경영·경제 전문", "avatar": "최"},
                {"name": "정수아", "specialty": "소설 전문", "avatar": "정"},
            ]

            theme_comments = {
                "work": "업무 효율을 높이고 커리어를 성장시키는 실용적인 인사이트가 가득합니다. 실전에 바로 적용할 수 있는 구체적인 방법론이 인상적입니다.",
                "healing": "지친 마음에 따뜻한 위로를 건네는 책입니다. 일상의 소소한 행복을 다시 느낄 수 있게 해줍니다.",
                "growth": "더 나은 나를 만들고 싶은 모든 분들께 추천합니다. 성장을 위한 구체적이고 실천 가능한 방법들을 제시합니다.",
                "goals": "목표를 현실로 만드는 구체적인 실행 전략을 배울 수 있습니다. 동기부여와 함께 실천력을 높여줍니다.",
            }

            result = []
            for i, book in enumerate(books):
                curator = fallback_curators[i % len(fallback_curators)]
                theme = book.get("theme", "growth")
                comment = theme_comments.get(theme, theme_comments["growth"])

                result.append(
                    {
                        "book_id": book.get("id"),
                        "curator_name": curator["name"],
                        "curator_specialty": curator["specialty"],
                        "curator_avatar": curator["avatar"],
                        "comment": comment,
                    }
                )

            return result

    curator_service = DummyCuratorService()
    print("⚠️ 더미 Curator 서비스 사용 중")


# ==================== 설정 검증 ====================
def validate_settings():
    """필수 설정 검증"""
    errors = []

    if not settings.DATABASE_URL:
        errors.append("DATABASE_URL이 설정되지 않았습니다.")

    if (
        not settings.SECRET_KEY
        or settings.SECRET_KEY == "your-secret-key-change-this-in-production"
    ):
        if not settings.DEBUG:
            errors.append("프로덕션 환경에서는 SECRET_KEY를 설정해야 합니다.")

    if errors:
        print("\n⚠️ 설정 검증 경고:")
        for error in errors:
            print(f"  - {error}")
    else:
        print("✅ 모든 필수 설정이 올바르게 구성되었습니다.")


# 설정 검증 실행
validate_settings()


# OAuth 설정 검증 (선택사항 - main.py에서 호출)
def check_oauth_config():
    """OAuth 설정이 제대로 되어있는지 확인"""
    warnings = []

    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        warnings.append("⚠️ Google OAuth 설정이 없습니다.")

    if not settings.KAKAO_CLIENT_ID or not settings.KAKAO_CLIENT_SECRET:
        warnings.append("⚠️ Kakao OAuth 설정이 없습니다.")

    if not settings.NAVER_LOGIN_CLIENT_ID or not settings.NAVER_LOGIN_CLIENT_SECRET:
        warnings.append("⚠️ Naver OAuth 설정이 없습니다.")

    if warnings:
        print("\n".join(warnings))
        print("💡 소셜 로그인을 사용하려면 .env 파일에 OAuth 설정을 추가하세요.\n")
    else:
        print("✅ OAuth 설정 완료")
