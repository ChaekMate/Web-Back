"""
ChaekMate Backend API
FastAPI 애플리케이션 메인 엔트리포인트
"""

import asyncio
import sys
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.v1 import analytics, auth, beta_access, beta_surveys, books, erp, inquiry, mypage, notice, notifications, recommendations, reports, reviews, sentences, wishlist
from app.core.config import settings
from app.core.database import init_db
from app.core.middleware import AuditLogMiddleware, BodySizeLimitMiddleware, CSRFMiddleware, RateLimitMiddleware, RequestContextMiddleware, SecurityHeadersMiddleware

_book_sync_scheduler_task: asyncio.Task | None = None
_book_sync_last_run_date: date | None = None
_book_sync_running = False


async def _run_daily_book_sync() -> None:
    global _book_sync_running

    if _book_sync_running:
        return

    _book_sync_running = True
    backend_dir = Path(__file__).resolve().parent
    command = [
        sys.executable,
        "scripts/run_book_sync_pipeline.py",
        "--target-total",
        str(settings.BOOK_SYNC_AUTO_TARGET_TOTAL),
        "--page-size",
        str(settings.BOOK_SYNC_AUTO_PAGE_SIZE),
        "--max-pages-per-query",
        str(settings.BOOK_SYNC_AUTO_MAX_PAGES_PER_QUERY),
        "--ai-limit",
        str(settings.BOOK_SYNC_AUTO_AI_LIMIT),
    ]

    try:
        print(f"🕓 일일 도서 동기화 시작: {' '.join(command)}")
        process = await asyncio.create_subprocess_exec(
            *command,
            cwd=str(backend_dir),
        )
        return_code = await process.wait()
        if return_code == 0:
            print("✅ 일일 도서 동기화 완료")
        else:
            print(f"⚠️ 일일 도서 동기화 실패: exit_code={return_code}")
    except Exception as exc:
        print(f"⚠️ 일일 도서 동기화 실행 오류: {exc}")
    finally:
        _book_sync_running = False


async def _book_sync_scheduler_loop() -> None:
    global _book_sync_last_run_date

    while True:
        now = datetime.now()
        should_run_today = (
            settings.BOOK_SYNC_AUTO_ENABLED
            and _book_sync_last_run_date != now.date()
            and (now.hour, now.minute) >= (settings.BOOK_SYNC_AUTO_HOUR, settings.BOOK_SYNC_AUTO_MINUTE)
        )
        if should_run_today:
            _book_sync_last_run_date = now.date()
            await _run_daily_book_sync()

        wait_seconds = 60 - datetime.now().second
        await asyncio.sleep(max(wait_seconds, 1))


@asynccontextmanager
async def lifespan(_: FastAPI):
    global _book_sync_scheduler_task

    init_db()
    print("✅ 데이터베이스 초기화 완료")
    if settings.BOOK_SYNC_AUTO_ENABLED:
        _book_sync_scheduler_task = asyncio.create_task(_book_sync_scheduler_loop())
        print(
            f"✅ 일일 도서 동기화 스케줄러 활성화: "
            f"{settings.BOOK_SYNC_AUTO_HOUR:02d}:{settings.BOOK_SYNC_AUTO_MINUTE:02d}"
        )
    try:
        yield
    finally:
        if _book_sync_scheduler_task:
            _book_sync_scheduler_task.cancel()
            try:
                await _book_sync_scheduler_task
            except asyncio.CancelledError:
                pass
            _book_sync_scheduler_task = None


app = FastAPI(
    title=settings.PROJECT_NAME,
    description="AI 기반 도서 추천 및 비교 플랫폼",
    version=settings.VERSION,
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    lifespan=lifespan,
)

if settings.TRUSTED_HOSTS:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.TRUSTED_HOSTS)

app.add_middleware(GZipMiddleware, minimum_size=1200, compresslevel=5)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=settings.CORS_ALLOW_METHODS,
    allow_headers=settings.CORS_ALLOW_HEADERS,
    expose_headers=settings.CORS_EXPOSE_HEADERS,
    max_age=settings.CORS_MAX_AGE,
)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(CSRFMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(AuditLogMiddleware)

static_dir = Path(__file__).resolve().parent / "static"
static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


def _error_payload(request: Request, detail: str) -> dict[str, str]:
    return {
        "detail": detail,
        "request_id": getattr(request.state, "request_id", "unknown"),
    }


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=_error_payload(request, "유효하지 않은 요청입니다."),
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    detail = exc.detail if 400 <= exc.status_code < 500 and isinstance(exc.detail, str) else "요청을 처리할 수 없습니다."
    return JSONResponse(
        status_code=exc.status_code,
        content=_error_payload(request, detail),
        headers=exc.headers,
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content=_error_payload(request, "서버 오류가 발생했습니다. 잠시 후 다시 시도해주세요."),
    )


@app.get("/")
async def root():
    return {
        "message": "ChaekMate API Server",
        "status": "running",
        "version": settings.VERSION,
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy"}


app.include_router(auth.router, prefix=f"{settings.API_V1_PREFIX}/auth", tags=["인증"])
app.include_router(books.router, prefix=f"{settings.API_V1_PREFIX}/books", tags=["도서"])
app.include_router(recommendations.router, prefix=f"{settings.API_V1_PREFIX}/recommendations", tags=["AI 추천"])
app.include_router(wishlist.router, prefix="/api/v1/wishlist", tags=["Wishlist"])
app.include_router(analytics.router, prefix="/api/v1/analytics", tags=["Analytics"])
app.include_router(mypage.router, prefix="/api/v1/mypage", tags=["MyPage"])
app.include_router(sentences.router, prefix="/api/v1/sentences", tags=["Sentence SNS"])
app.include_router(reviews.router, prefix="/api/v1/reviews", tags=["Reviews"])
app.include_router(inquiry.router)
app.include_router(notice.router)
app.include_router(notifications.router)
app.include_router(reports.router)
app.include_router(beta_access.router)
app.include_router(beta_surveys.router)
app.include_router(erp.router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
    )
