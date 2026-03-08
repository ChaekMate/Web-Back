"""
ChaekMate Backend API
FastAPI 애플리케이션 메인 엔트리포인트
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.core.config import settings
from app.core.database import init_db
from app.api.v1 import inquiry, notice, notifications, reports, beta_surveys, erp

# 라우터 import
from app.api.v1 import auth, books, recommendations, wishlist, analytics, mypage, sentences, reviews

# FastAPI 앱 생성
app = FastAPI(
    title=settings.PROJECT_NAME,
    description="AI 기반 도서 추천 및 비교 플랫폼",
    version=settings.VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

static_dir = Path(__file__).resolve().parent / "static"
static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.on_event("startup")
async def startup_event():
    """서버 시작 시 실행"""
    init_db()
    print("✅ 데이터베이스 초기화 완료")


@app.get("/")
async def root():
    """헬스 체크 엔드포인트"""
    return {
        "message": "ChaekMate API Server",
        "status": "running",
        "version": settings.VERSION
    }


@app.get("/health")
async def health_check():
    """헬스 체크"""
    return {"status": "healthy"}


# 라우터 등록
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
