import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from pydantic_settings import BaseSettings
from typing import Optional
from urllib.parse import urlparse

# .env 로드
env_path = Path(__file__).parent.parent.parent / ".env"
load_dotenv(env_path)
print(f"📝 [config] .env 로드: {env_path}")


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _parse_csv(value: str | None, default: list[str] | None = None) -> list[str]:
    if value is None:
        return list(default or [])
    return [item.strip() for item in str(value).split(",") if item.strip()]


def _strip_trailing_slash(value: str) -> str:
    return str(value).rstrip("/")


def _default_local_origin(
    port: str,
    *,
    host_env: str,
    scheme_env: str,
    default_host: str = "127.0.0.1",
) -> str:
    host = (os.getenv(host_env) or os.getenv("LOCAL_DEV_HOST") or default_host).strip() or default_host
    scheme = (os.getenv(scheme_env) or os.getenv("LOCAL_DEV_SCHEME") or "http").strip().lower() or "http"
    return f"{scheme}://{host}:{port}"


def _env_or_default_url(env_name: str, default_url: str) -> str:
    value = os.getenv(env_name)
    if value and value.strip():
        return _strip_trailing_slash(value.strip())
    return _strip_trailing_slash(default_url)


def _default_local_frontend_origins() -> list[str]:
    host = (os.getenv("LOCAL_DEV_FRONTEND_HOST") or os.getenv("LOCAL_DEV_HOST") or "127.0.0.1").strip() or "127.0.0.1"
    http_ports = _parse_csv(os.getenv("LOCAL_DEV_FRONTEND_PORTS"), default=["3000", "4173", "5173"])
    https_ports = _parse_csv(os.getenv("LOCAL_DEV_FRONTEND_HTTPS_PORTS"), default=[])
    origins = [f"http://{host}:{port}" for port in http_ports]
    origins.extend(f"https://{host}:{port}" for port in https_ports)
    return origins


def _default_trusted_hosts(*urls: str) -> list[str]:
    hosts = {"127.0.0.1", "testserver"}
    for value in urls:
        parsed = urlparse(value)
        if parsed.hostname:
            hosts.add(parsed.hostname)
    return sorted(hosts)


def _build_callback_url(base_url: str, path: str) -> str:
    return f"{_strip_trailing_slash(base_url)}{path}"


class Settings:
    """애플리케이션 설정"""

    # ==================== 기본 설정 ====================
    PROJECT_NAME: str = "ChaekMate API"
    VERSION: str = "1.0.0"
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development").strip().lower()
    DEBUG: bool = _parse_bool(os.getenv("DEBUG"), default=False)
    API_V1_PREFIX: str = "/api/v1"

    # ==================== 서버 설정 ====================
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8000"))
    BACKEND_PUBLIC_URL: str = _env_or_default_url(
        "BACKEND_PUBLIC_URL",
        _default_local_origin(
            os.getenv("LOCAL_DEV_BACKEND_PORT") or os.getenv("PORT") or "8000",
            host_env="LOCAL_DEV_BACKEND_HOST",
            scheme_env="LOCAL_DEV_BACKEND_SCHEME",
        ),
    )

    # ==================== 데이터베이스 ====================
    DATABASE_URL: str = os.getenv("DATABASE_URL", "")

    # Google OAuth
    GOOGLE_CLIENT_ID: Optional[str] = os.getenv("GOOGLE_CLIENT_ID")
    GOOGLE_CLIENT_SECRET: Optional[str] = os.getenv("GOOGLE_CLIENT_SECRET")
    GOOGLE_REDIRECT_URI: str = _env_or_default_url(
        "GOOGLE_REDIRECT_URI",
        _build_callback_url(BACKEND_PUBLIC_URL, "/api/v1/auth/google/callback"),
    )

    # Kakao OAuth
    KAKAO_CLIENT_ID: Optional[str] = os.getenv("KAKAO_CLIENT_ID")
    KAKAO_CLIENT_SECRET: Optional[str] = os.getenv("KAKAO_CLIENT_SECRET")
    KAKAO_REDIRECT_URI: str = _env_or_default_url(
        "KAKAO_REDIRECT_URI",
        _build_callback_url(BACKEND_PUBLIC_URL, "/api/v1/auth/kakao/callback"),
    )

    # Naver OAuth (로그인용)
    NAVER_LOGIN_CLIENT_ID: Optional[str] = os.getenv("NAVER_LOGIN_CLIENT_ID")
    NAVER_LOGIN_CLIENT_SECRET: Optional[str] = os.getenv("NAVER_LOGIN_CLIENT_SECRET")
    NAVER_LOGIN_REDIRECT_URI: str = _env_or_default_url(
        "NAVER_LOGIN_REDIRECT_URI",
        _build_callback_url(BACKEND_PUBLIC_URL, "/api/v1/auth/naver/callback"),
    )

    class Config:
        env_file = ".env"
        case_sensitive = True

    # ==================== 프론트엔드 설정 ====================
    FRONTEND_URL: str = _env_or_default_url(
        "FRONTEND_URL",
        _default_local_origin(
            os.getenv("LOCAL_DEV_FRONTEND_PORT") or "3000",
            host_env="LOCAL_DEV_FRONTEND_HOST",
            scheme_env="LOCAL_DEV_FRONTEND_SCHEME",
        ),
    )

    # ==================== 외부 API ====================
    # Naver Books API
    NAVER_CLIENT_ID: str = os.getenv("NAVER_CLIENT_ID", "")
    NAVER_CLIENT_SECRET: str = os.getenv("NAVER_CLIENT_SECRET", "")

    # Google Gemini API
    GOOGLE_API_KEY: str = os.getenv("GOOGLE_API_KEY", "")

    # ==================== CORS 설정 ====================
    CORS_ORIGINS: list[str] = _parse_csv(
        os.getenv("CORS_ORIGINS"),
        default=sorted(
            {
                FRONTEND_URL,
                *([] if ENVIRONMENT == "production" else _default_local_frontend_origins()),
            }
        ),
    )
    CORS_ALLOW_METHODS: list[str] = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    CORS_ALLOW_HEADERS: list[str] = [
        "Authorization",
        "Content-Type",
        "Cache-Control",
        "Pragma",
        "X-CSRF-Token",
        "X-Request-ID",
        "X-Tenant-ID",
    ]
    CORS_EXPOSE_HEADERS: list[str] = ["X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining", "Retry-After"]
    CORS_MAX_AGE: int = int(os.getenv("CORS_MAX_AGE", "600"))

    # ==================== 보안 설정 ====================
    SECRET_KEY: str = os.getenv("SECRET_KEY_CURRENT") or os.getenv(
        "SECRET_KEY", "your-secret-key-change-this-in-production"
    )
    SECRET_KEY_CURRENT: str = SECRET_KEY
    SECRET_KEY_FALLBACKS: list[str] = _parse_csv(os.getenv("SECRET_KEY_FALLBACKS"))
    JWT_ACTIVE_KID: str = os.getenv("JWT_ACTIVE_KID", "v1")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7  # ✅ 추가됨
    DEFAULT_TENANT_ID: str = os.getenv("DEFAULT_TENANT_ID", "public")
    TENANT_HEADER_NAME: str = "X-Tenant-ID"
    REQUEST_ID_HEADER_NAME: str = "X-Request-ID"
    COOKIE_SECURE: bool = _parse_bool(os.getenv("COOKIE_SECURE"), default=ENVIRONMENT == "production")
    COOKIE_HTTPONLY: bool = True
    COOKIE_SAMESITE: str = os.getenv("COOKIE_SAMESITE", "lax").strip().lower()
    COOKIE_DOMAIN: Optional[str] = os.getenv("COOKIE_DOMAIN") or None
    ACCESS_COOKIE_NAME: str = os.getenv("ACCESS_COOKIE_NAME", "chaekmate_access_token")
    REFRESH_COOKIE_NAME: str = os.getenv("REFRESH_COOKIE_NAME", "chaekmate_refresh_token")
    CSRF_COOKIE_NAME: str = os.getenv("CSRF_COOKIE_NAME", "chaekmate_csrf")
    OAUTH_STATE_COOKIE_PREFIX: str = "chaekmate_oauth_state"
    CSRF_HEADER_NAME: str = "X-CSRF-Token"
    CSRF_TOKEN_BYTES: int = int(os.getenv("CSRF_TOKEN_BYTES", "32"))
    TRUSTED_HOSTS: list[str] = _parse_csv(
        os.getenv("TRUSTED_HOSTS"),
        default=_default_trusted_hosts(BACKEND_PUBLIC_URL, FRONTEND_URL),
    )
    RATE_LIMIT_WINDOW_SECONDS: int = int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
    RATE_LIMIT_REQUESTS: int = int(os.getenv("RATE_LIMIT_REQUESTS", "240"))
    AUTH_RATE_LIMIT_REQUESTS: int = int(os.getenv("AUTH_RATE_LIMIT_REQUESTS", "30"))
    AUTH_BRUTE_FORCE_MAX_ATTEMPTS: int = int(
        os.getenv("AUTH_BRUTE_FORCE_MAX_ATTEMPTS", os.getenv("AUTH_RATE_LIMIT_REQUESTS", "30"))
    )
    AUTH_BRUTE_FORCE_WINDOW_SECONDS: int = int(
        os.getenv("AUTH_BRUTE_FORCE_WINDOW_SECONDS", os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
    )
    HSTS_MAX_AGE: int = int(os.getenv("HSTS_MAX_AGE", "63072000"))
    ENABLE_HSTS: bool = _parse_bool(os.getenv("ENABLE_HSTS"), default=True)
    ALLOW_HTTP_OUTBOUND: bool = _parse_bool(os.getenv("ALLOW_HTTP_OUTBOUND"), default=False)
    ALLOWED_HTTP_FETCH_HOSTS: list[str] = _parse_csv(
        os.getenv("ALLOWED_HTTP_FETCH_HOSTS"),
        default=[
            "accounts.google.com",
            "oauth2.googleapis.com",
            "www.googleapis.com",
            "kauth.kakao.com",
            "kapi.kakao.com",
            "nid.naver.com",
            "openapi.naver.com",
        ],
    )
    OUTBOUND_ALLOWED_HOSTS: list[str] = _parse_csv(
        os.getenv("OUTBOUND_ALLOWED_HOSTS"),
        default=ALLOWED_HTTP_FETCH_HOSTS,
    )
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
    MAX_REQUEST_BODY_SIZE: int = int(os.getenv("MAX_REQUEST_BODY_SIZE", str(2 * 1024 * 1024)))
    OBJECT_STORAGE_PROVIDER: str = os.getenv("OBJECT_STORAGE_PROVIDER", "local").strip().lower()
    R2_ACCOUNT_ID: str = os.getenv("R2_ACCOUNT_ID", "").strip()
    R2_ACCESS_KEY_ID: str = os.getenv("R2_ACCESS_KEY_ID", "").strip()
    R2_SECRET_ACCESS_KEY: str = os.getenv("R2_SECRET_ACCESS_KEY", "").strip()
    R2_BUCKET_NAME: str = os.getenv("R2_BUCKET_NAME", "").strip()
    R2_REGION: str = os.getenv("R2_REGION", "auto").strip() or "auto"
    R2_ENDPOINT_URL: str = _env_or_default_url(
        "R2_ENDPOINT_URL",
        f"https://{os.getenv('R2_ACCOUNT_ID', '').strip()}.r2.cloudflarestorage.com"
        if os.getenv("R2_ACCOUNT_ID", "").strip()
        else "",
    )
    R2_PUBLIC_BASE_URL: str = _env_or_default_url("R2_PUBLIC_BASE_URL", "")

    # ==================== 페이징 설정 ====================
    DEFAULT_PAGE_SIZE: int = 20
    MAX_PAGE_SIZE: int = 100

    # ==================== 도서 동기화 스케줄 설정 ====================
    BOOK_SYNC_AUTO_ENABLED: bool = _parse_bool(
        os.getenv("BOOK_SYNC_AUTO_ENABLED"),
        default=ENVIRONMENT != "production",
    )
    BOOK_SYNC_AUTO_HOUR: int = int(os.getenv("BOOK_SYNC_AUTO_HOUR", "4"))
    BOOK_SYNC_AUTO_MINUTE: int = int(os.getenv("BOOK_SYNC_AUTO_MINUTE", "0"))
    BOOK_SYNC_AUTO_MODE: str = os.getenv("BOOK_SYNC_AUTO_MODE", "refresh").strip().lower()
    BOOK_SYNC_AUTO_TARGET_TOTAL: Optional[int] = (
        int(os.getenv("BOOK_SYNC_AUTO_TARGET_TOTAL"))
        if os.getenv("BOOK_SYNC_AUTO_TARGET_TOTAL")
        else None
    )
    BOOK_SYNC_AUTO_DISPLAY: int = int(os.getenv("BOOK_SYNC_AUTO_DISPLAY", "100"))
    BOOK_SYNC_AUTO_MAX_PAGES_PER_QUERY: int = int(os.getenv("BOOK_SYNC_AUTO_MAX_PAGES_PER_QUERY", "2"))
    BOOK_SYNC_AUTO_SLEEP_SECONDS: float = float(os.getenv("BOOK_SYNC_AUTO_SLEEP_SECONDS", "0.2"))
    BOOK_SYNC_AUTO_COMMIT_BATCH: int = int(os.getenv("BOOK_SYNC_AUTO_COMMIT_BATCH", "200"))

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT == "production"

    @property
    def all_jwt_keys(self) -> list[str]:
        keys = [self.SECRET_KEY, *self.SECRET_KEY_FALLBACKS]
        return [key for key in keys if key]

    @property
    def frontend_origin(self) -> str:
        parsed = urlparse(self.FRONTEND_URL)
        return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else self.FRONTEND_URL

    @property
    def backend_origin(self) -> str:
        parsed = urlparse(self.BACKEND_PUBLIC_URL)
        return f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else self.BACKEND_PUBLIC_URL

    @property
    def auth_cookie_bridge_available(self) -> bool:
        frontend_host = urlparse(self.FRONTEND_URL).hostname or ""
        backend_host = urlparse(self.BACKEND_PUBLIC_URL).hostname or ""
        if not frontend_host or not backend_host:
            return False
        if self.COOKIE_DOMAIN:
            cookie_scope = self.COOKIE_DOMAIN.lstrip(".").lower()
            return frontend_host.lower().endswith(cookie_scope) and backend_host.lower().endswith(cookie_scope)
        return frontend_host.lower() == backend_host.lower()

    @property
    def requires_frontend_token_bridge(self) -> bool:
        return not self.auth_cookie_bridge_available

    @property
    def csp_policy(self) -> str:
        connect_sources = sorted(
            {
                "'self'",
                self.frontend_origin,
                self.backend_origin,
                "https://accounts.google.com",
                "https://oauth2.googleapis.com",
                "https://www.googleapis.com",
                "https://kauth.kakao.com",
                "https://kapi.kakao.com",
                "https://nid.naver.com",
                "https://openapi.naver.com",
            }
        )
        style_sources = ["'self'", "'unsafe-inline'", "https://cdnjs.cloudflare.com", "https://cdn.jsdelivr.net"]
        font_sources = ["'self'", "https://cdnjs.cloudflare.com", "https://cdn.jsdelivr.net", "data:"]
        image_sources = ["'self'", "data:", "blob:", "https:"]
        script_sources = ["'self'", "'unsafe-inline'", "https://cdnjs.cloudflare.com", "https://cdn.jsdelivr.net"]
        return "; ".join(
            [
                "default-src 'self'",
                f"script-src {' '.join(script_sources)}",
                f"style-src {' '.join(style_sources)}",
                f"font-src {' '.join(font_sources)}",
                f"img-src {' '.join(image_sources)}",
                f"connect-src {' '.join(connect_sources)}",
                "frame-ancestors 'none'",
                "object-src 'none'",
                "base-uri 'self'",
                "form-action 'self'",
            ]
        )


settings = Settings()

# ==================== 설정 확인 로그 ====================
db_url = "configured" if settings.DATABASE_URL else "missing"
print(f"🔍 DATABASE_URL 상태: {db_url}")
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
