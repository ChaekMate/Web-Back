"""
도서 API 엔드포인트
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func
from typing import List, Optional
from pydantic import BaseModel
from app.core.database import get_db
from app.models.book import Book
from app.services.book_service import BookService
from app.schemas.compare import BookCompareRequest
from datetime import datetime, timedelta
from app.core.config import settings, curator_service

# AI curator 연동
import sys
from pathlib import Path

# AI curator 경로 설정 및 import
CURATOR_AI_AVAILABLE = False
try:
    # AI/ai/curator 경로
    backend_root = Path(__file__).resolve().parent.parent.parent.parent
    ai_curator_path = backend_root.parent / "AI" / "ai" / "curator"

    print(f"🔍 AI Curator 경로: {ai_curator_path}")
    print(f"🔍 경로 존재: {ai_curator_path.exists()}")

    if ai_curator_path.exists():
        sys.path.insert(0, str(ai_curator_path))

        # .env 로드
        from dotenv import load_dotenv

        env_path = ai_curator_path / ".env"
        load_dotenv(env_path)
        print(f"📝 .env 로드: {env_path}")

        from gemini_service import CuratorAIService

        CURATOR_AI_AVAILABLE = True
        print("✅ Curator AI 로드 성공")
    else:
        print(f"⚠️ AI Curator 경로를 찾을 수 없습니다: {ai_curator_path}")
except Exception as e:
    print(f"❌ Curator AI 로드 실패: {e}")
    import traceback

    traceback.print_exc()

router = APIRouter()

# 허용된 테마 목록
ALLOWED_THEMES = ["work", "healing", "growth", "goals"]

# 기본 이미지 URL
DEFAULT_IMAGE = "https://via.placeholder.com/150x220/e0e0e0/999999?text=No+Image"

def serialize_book_summary(book: Book) -> dict:
    """Book 모델을 요약 형태로 변환 (목록용)"""
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else "",
        "publisher": book.publisher.replace("^", ", ") if book.publisher else "",
        "isbn": book.isbn,
        "cover_image": book.cover_image or DEFAULT_IMAGE,
        "price": book.price,
        "rating": book.rating,
        "theme": book.theme,
    }


def serialize_book(book: Book) -> dict:
    """Book 모델을 전체 형태로 변환 (상세 페이지용)"""
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else "",
        "publisher": book.publisher.replace("^", ", ") if book.publisher else "",
        "isbn": book.isbn,
        "cover_image": book.cover_image or DEFAULT_IMAGE,
        "description": book.description,
        "price": book.price,
        "rating": book.rating,
        "theme": book.theme,
        "published_date": str(book.published_date) if book.published_date else None,
        "page_count": book.page_count,
    }


@router.get("/all")
def get_all_books(db: Session = Depends(get_db)):
    """전체 도서 목록 조회"""
    books = db.query(Book).all()
    return {
        "success": True,
        "data": [serialize_book_summary(book) for book in books],
    }


@router.get("/popular")
def get_popular_books(
    limit: int = Query(default=20, ge=1, le=100, description="조회할 도서 개수"),
    period: Optional[str] = Query(
        None,
        pattern="^(weekly|monthly|yearly)$",
        description="기간 필터 (weekly, monthly, yearly) - 미지정시 전체",
    ),
    theme: Optional[str] = Query(None, description="테마 필터"),
    db: Session = Depends(get_db),
):
    """인기 도서 조회 (기간별, 테마별 필터 지원)"""

    # 기본 쿼리
    query = db.query(Book)

    # 테마 필터
    if theme and theme != "all":
        query = query.filter(Book.theme == theme)
        print(f"🔍 테마 필터 적용: {theme}")

    # 기간별 필터 (출간일 기준) - period가 지정된 경우에만 적용
    # 베스트셀러는 최근 출간된 책 중에서 인기 있는 책을 보여줌
    if period:
        today = datetime.now()
        if period == "weekly":
            # 최근 3개월 내 출간 도서 중 인기 도서
            start_date = today - timedelta(days=90)
            query = query.filter(Book.published_date >= start_date.date())
            print(
                f"📅 기간 필터 적용: 주간 (최근 3개월 출간 도서, 시작일: {start_date.date()})"
            )
        elif period == "monthly":
            # 최근 6개월 내 출간 도서 중 인기 도서
            start_date = today - timedelta(days=180)
            query = query.filter(Book.published_date >= start_date.date())
            print(
                f"📅 기간 필터 적용: 월간 (최근 6개월 출간 도서, 시작일: {start_date.date()})"
            )
        elif period == "yearly":
            # 최근 3년 내 출간 도서 중 인기 도서
            start_date = today - timedelta(days=1095)
            query = query.filter(Book.published_date >= start_date.date())
            print(
                f"📅 기간 필터 적용: 연간 (최근 3년 출간 도서, 시작일: {start_date.date()})"
            )
    else:
        print(f"📅 기간 필터 없음 - 전체 도서 조회")

    # 인기도 기준 정렬 (평점 + 클릭수)
    query = query.order_by(Book.rating.desc(), Book.click_count.desc())

    books = query.limit(limit).all()

    print(f"📊 필터 후 도서 개수: {len(books)}")

    books_with_ranking = []
    for index, book in enumerate(books, start=1):
        book_data = serialize_book_summary(book)
        book_data["ranking"] = index

        import random

        if index == 1:
            book_data["ranking_change"] = random.choice([0, 1, 2, 3])
        elif index <= 3:
            book_data["ranking_change"] = random.choice([-1, 0, 1, 2])
        elif index == limit:
            book_data["ranking_change"] = random.choice([-2, -1, 0])
        else:
            book_data["ranking_change"] = random.choice([-1, 0, 1, None])

        books_with_ranking.append(book_data)

    return {
        "success": True,
        "data": books_with_ranking,
        "filters": {"period": period, "theme": theme},
    }


@router.get("/theme/{theme}")
def get_theme_books(
    theme: str,
    sort: str = Query(
        "popular", pattern="^(popular|recent|review|rating|price-low|price-high)$"
    ),
    page: int = Query(1, ge=1, description="페이지 번호"),
    limit: int = Query(20, ge=1, le=100, description="페이지당 도서 개수"),
    db: Session = Depends(get_db),
):
    """테마별 도서 조회 (정렬 지원)"""
    if theme not in ALLOWED_THEMES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid theme. Allowed themes: {', '.join(ALLOWED_THEMES)}",
        )

    # 기본 쿼리
    query = db.query(Book).filter(Book.theme == theme)

    # 정렬
    if sort == "popular":
        query = query.order_by(Book.rating.desc(), Book.click_count.desc())
    elif sort == "recent":
        query = query.order_by(Book.published_date.desc())
    elif sort == "review":
        query = query.order_by(Book.rating.desc())
    elif sort == "rating":
        query = query.order_by(Book.rating.desc())
    elif sort == "price-low":
        query = query.order_by(Book.price.asc())
    elif sort == "price-high":
        query = query.order_by(Book.price.desc())

    # 전체 개수
    total = query.count()

    # 페이지네이션
    offset = (page - 1) * limit
    books = query.offset(offset).limit(limit).all()

    return {
        "success": True,
        "data": [serialize_book_summary(book) for book in books],
        "pagination": {
            "total": total,
            "page": page,
            "limit": limit,
            "total_pages": (total + limit - 1) // limit if total > 0 else 0,
        },
        "filters": {"theme": theme, "sort": sort},
    }


@router.get("/curator-picks")
async def get_curator_picks(
    limit: int = Query(3, ge=1, le=10), db: Session = Depends(get_db)
):
    """큐레이터 추천 도서 (AI 멘트 포함)"""
    try:
        from app.core.config import curator_service

        # 1. DB에서 테마별로 책 가져오기
        themes = ["work", "healing", "growth", "goals"]
        books_per_theme = (limit // len(themes)) + 1

        all_books = []
        for theme in themes:
            theme_books = (
                db.query(Book)
                .filter(Book.theme == theme)
                .order_by(func.random())
                .limit(books_per_theme)
                .all()
            )
            all_books.extend(theme_books)

        # 2. limit 만큼만 랜덤 선택
        import random

        random.shuffle(all_books)
        selected_books = all_books[:limit]

        if not selected_books:
            return {"success": True, "data": []}

        # 3. 도서 정보를 딕셔너리로 변환
        books_data = [
            {
                "id": book.id,
                "title": book.title,
                "author": book.author.replace("^", ", ") if book.author else "",
                "publisher": book.publisher,
                "price": book.price,
                "cover_image": book.cover_image,
                "theme": book.theme,
                "description": book.description,
            }
            for book in selected_books
        ]

        print(f"📚 선택된 책: {[b['title'] for b in books_data]}")

        # 4. AI가 책을 분석하고 큐레이터 지정 + 멘트 생성
        curator_recommendations = curator_service.generate_comments_for_books(
            books_data
        )

        # 5. 응답 데이터 구성
        response_data = []
        for book_data, curator_rec in zip(books_data, curator_recommendations):
            combined_data = {
                **book_data,
                "curator_name": curator_rec["curator_name"],
                "curator_specialty": curator_rec["curator_specialty"],
                "curator_avatar": curator_rec["curator_avatar"],
                "curator_comment": curator_rec["comment"],
            }
            response_data.append(combined_data)

            # 로그 출력
            print(f"✅ {book_data['title']}")
            print(f"   큐레이터: {curator_rec['curator_name']}")
            print(f"   멘트: {curator_rec['comment'][:50]}...")

        return {"success": True, "data": response_data}

    except Exception as e:
        print(f"❌ 큐레이터 추천 로드 실패: {e}")
        import traceback

        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/by-age")
async def get_books_by_age(
    age: str = Query(..., pattern="^(10s|20s|30s|40s|50s)$"),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """연령별 추천 도서 (랜덤)"""
    from app.utils.formatters import format_book_data

    # ✅ random()으로 정렬하여 매번 다른 책 반환
    books = (
        db.query(Book)
        .filter(Book.age_group == age)
        .order_by(func.random())
        .limit(limit)
        .all()
    )  # ✅ rating -> random()

    return {
        "success": True,
        "age": age,
        "data": [format_book_data(book) for book in books],
    }


@router.get("/new")
def get_new_books(
    limit: int = Query(default=20, ge=1, le=100, description="조회할 도서 개수"),
    offset: int = Query(default=0, ge=0, description="건너뛸 개수"),
    db: Session = Depends(get_db),
):
    """
    신간 도서 조회

    - **limit**: 조회할 도서 개수 (기본값: 20, 최대: 100)
    - **offset**: 건너뛸 개수 (페이지네이션용, 기본값: 0)
    """
    # 출간일 기준 최신순 정렬
    books = (
        db.query(Book)
        .order_by(Book.published_date.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )

    # 전체 개수
    total = db.query(Book).count()

    return {
        "success": True,
        "total": total,
        "data": [serialize_book_summary(book) for book in books],
    }


@router.get("/search")
def search_books(
    q: str = Query(..., description="검색 키워드"),
    limit: int = Query(default=20, ge=1, le=100, description="조회할 도서 개수"),
    offset: int = Query(default=0, ge=0, description="건너뛸 개수"),
    db: Session = Depends(get_db),
):
    """도서 검색"""
    books, total = BookService.search_books(db, q, limit, offset)
    return {
        "success": True,
        "total": total,
        "limit": limit,
        "offset": offset,
        "data": [serialize_book_summary(book) for book in books],
    }


@router.get("/new-books")
def get_new_books_filtered(
    period: Optional[str] = Query(
        None,
        pattern="^(week|month|three-months)$",
        description="기간 (week, month, three-months) - 미지정시 전체",
    ),  # ✨ None이 기본값
    category: Optional[str] = Query(None, description="카테고리 필터"),
    sort: str = Query(
        "recent",
        pattern="^(recent|popular|review|price-low|price-high)$",
        description="정렬 방식",
    ),
    page: int = Query(1, ge=1, description="페이지 번호"),
    limit: int = Query(9, ge=1, le=100, description="페이지당 항목 수"),
    db: Session = Depends(get_db),
):
    """
    도서 목록 조회 (필터링 및 정렬 지원)

    - **period**: 기간 필터 (선택사항)
        - None: 전체 도서
        - week: 이번주 (최근 7일)
        - month: 이번달 (최근 30일)
        - three-months: 최근 3개월 (최근 90일)
    """
    try:
        # ✨ 기본 쿼리 - 모든 도서
        query = db.query(Book)

        # ✨ period가 지정된 경우에만 기간 필터 적용
        if period:
            today = datetime.now()
            if period == "week":
                start_date = today - timedelta(days=7)
            elif period == "month":
                start_date = today - timedelta(days=30)
            elif period == "three-months":
                start_date = today - timedelta(days=90)
            else:
                # 잘못된 period 값
                start_date = None

            if start_date:
                query = query.filter(Book.published_date >= start_date.date())
                print(f"📅 기간 필터 적용: {period} (시작일: {start_date.date()})")
        else:
            print(f"📅 기간 필터 없음 - 전체 도서 조회")

        # 카테고리 필터
        if category and category != "all":
            query = query.filter(Book.category == category)
            print(f"🔍 카테고리 필터 적용: {category}")

        # 정렬
        if sort == "recent":
            query = query.order_by(Book.published_date.desc())
        elif sort == "popular":
            query = query.order_by(Book.rating.desc(), Book.click_count.desc())
        elif sort == "review":
            query = query.order_by(Book.rating.desc())
        elif sort == "price-low":
            query = query.order_by(Book.price.asc())
        elif sort == "price-high":
            query = query.order_by(Book.price.desc())

        # 전체 개수
        total = query.count()
        print(f"📊 필터 후 전체 개수: {total}")

        # 페이지네이션
        offset = (page - 1) * limit
        books = query.offset(offset).limit(limit).all()

        print(f"📚 반환된 도서 개수: {len(books)}")

        return {
            "success": True,
            "data": [serialize_book_summary(book) for book in books],
            "pagination": {
                "total": total,
                "page": page,
                "limit": limit,
                "total_pages": (total + limit - 1) // limit if total > 0 else 0,
            },
            "filters": {"period": period, "category": category, "sort": sort},
        }

    except Exception as e:
        print(f"❌ 에러: {e}")
        import traceback

        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{book_id}/related")
def get_related_books(
    book_id: int,
    limit: int = Query(default=4, ge=1, le=20, description="조회할 도서 개수"),
    db: Session = Depends(get_db),
):
    """
    이 책과 함께 본 책 (같은 테마의 랜덤 도서)

    - **book_id**: 현재 보고 있는 도서 ID
    - **limit**: 조회할 도서 개수 (기본값: 4, 최대: 20)
    """
    current_book = db.query(Book).filter(Book.id == book_id).first()
    if not current_book:
        raise HTTPException(status_code=404, detail="Book not found")

    related_books = (
        db.query(Book)
        .filter(Book.theme == current_book.theme)
        .filter(Book.id != book_id)
        .order_by(func.random())  # ✨ db.func.random() → func.random()
        .limit(limit)
        .all()
    )

    return {
        "success": True,
        "current_book_theme": current_book.theme,
        "data": [serialize_book_summary(book) for book in related_books],
    }


@router.get("/random")
def get_random_books(
    limit: int = Query(default=8, ge=1, le=20, description="조회할 도서 개수"),
    db: Session = Depends(get_db),
):
    """
    랜덤 도서 조회 (위시리스트 추천용)

    - **limit**: 조회할 도서 개수 (기본값: 8, 최대: 20)
    - 매번 다른 도서를 랜덤하게 반환합니다
    """
    books = db.query(Book).order_by(func.random()).limit(limit).all()

    return {"success": True, "books": [serialize_book_summary(book) for book in books]}


@router.get("/{book_id}/store-link")
def get_store_link(
    book_id: int,
    store: str = Query(..., pattern="^(coupang|aladin|yes24|kyobo)$"),
    db: Session = Depends(get_db),
):
    """
    특정 서점의 도서 링크 조회

    - **book_id**: 도서 ID
    - **store**: 서점 (coupang, aladin, yes24, kyobo)
    """
    book = db.query(Book).filter(Book.id == book_id).first()

    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    links = {
        "coupang": book.coupang_link,
        "aladin": book.aladin_link,
        "yes24": book.yes24_link,
        "kyobo": book.kyobo_link,
    }

    store_link = links.get(store)

    if not store_link:
        raise HTTPException(status_code=404, detail=f"{store} 링크를 찾을 수 없습니다")

    return {"success": True, "url": store_link, "store": store}


@router.get("/{book_id}")
def get_book_detail(book_id: int, db: Session = Depends(get_db)):
    """도서 상세 조회"""
    book = BookService.get_book_by_id(db, book_id)

    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    return {
        "success": True,
        "data": serialize_book(book),
    }


@router.post("/compare")
def compare_books(request: BookCompareRequest, db: Session = Depends(get_db)):
    """도서 비교"""
    books = BookService.compare_books(db, request.book_ids)

    found_ids = {book.id for book in books}
    not_found_ids = [
        book_id for book_id in request.book_ids if book_id not in found_ids
    ]

    if len(books) < 2:
        raise HTTPException(
            status_code=400,
            detail=f"At least 2 books must be found. Not found IDs: {not_found_ids}",
        )

    books_data = [serialize_book(book) for book in books]

    prices = [book.price for book in books if book.price]
    ratings = [book.rating for book in books if book.rating]

    comparison_summary = {
        "lowest_price": min(prices) if prices else None,
        "highest_price": max(prices) if prices else None,
        "average_price": sum(prices) // len(prices) if prices else None,
        "highest_rating": max(ratings) if ratings else None,
        "lowest_rating": min(ratings) if ratings else None,
        "average_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
    }

    return {
        "success": True,
        "comparison_summary": comparison_summary,
        "books": books_data,
        "not_found_ids": not_found_ids if not_found_ids else [],
    }


class ClickTrackRequest(BaseModel):
    """클릭 추적 요청"""

    platform: str  # "coupang", "aladin", "yes24", "kyobo"


@router.post("/{book_id}/track-click")
async def track_affiliate_click(
    book_id: int, request: ClickTrackRequest, db: Session = Depends(get_db)
):
    """제휴 링크 클릭 추적"""
    book = db.query(Book).filter(Book.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    book.click_count += 1
    db.commit()

    links = {
        "coupang": book.coupang_link,
        "aladin": book.aladin_link,
        "yes24": book.yes24_link,
        "kyobo": book.kyobo_link,
    }

    platform_link = links.get(request.platform)

    if not platform_link:
        raise HTTPException(
            status_code=404, detail=f"{request.platform} link not available"
        )

    return {
        "success": True,
        "platform": request.platform,
        "redirect_url": platform_link,
        "message": f"{request.platform} 페이지로 이동합니다",
    }


# ============================================
# 위시리스트용 추가 엔드포인트 (기존 파일 끝에 추가)
# ============================================
