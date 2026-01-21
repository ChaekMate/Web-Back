"""
도서 API 엔드포인트
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func  # ✨ 추가!
from typing import List
from pydantic import BaseModel
from app.core.database import get_db
from app.models.book import Book
from app.services.book_service import BookService
from app.schemas.compare import BookCompareRequest

router = APIRouter()

# 허용된 테마 목록
ALLOWED_THEMES = ["work", "healing", "growth", "goals"]


def serialize_book_summary(book: Book) -> dict:
    """Book 모델을 요약 형태로 변환 (목록용)"""
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else "",
        "publisher": book.publisher.replace("^", ", ") if book.publisher else "",
        "isbn": book.isbn,
        "cover_image": book.cover_image,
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
        "cover_image": book.cover_image,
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
    limit: int = Query(default=10, ge=1, le=50, description="조회할 도서 개수"),
    db: Session = Depends(get_db),
):
    """인기 도서 조회 (순위 정보 포함)"""
    books = BookService.get_popular_books(db, limit)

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

    return {"success": True, "data": books_with_ranking}


@router.get("/theme/{theme}")
def get_theme_books(
    theme: str,
    limit: int = Query(default=6, ge=1, le=50, description="조회할 도서 개수"),
    db: Session = Depends(get_db),
):
    """테마별 도서 조회"""
    if theme not in ALLOWED_THEMES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid theme. Allowed themes: {', '.join(ALLOWED_THEMES)}",
        )

    books = BookService.get_theme_books(db, theme, limit)
    return {
        "success": True,
        "data": [serialize_book_summary(book) for book in books],
    }


@router.get("/curator-picks")
def get_curator_picks(
    limit: int = Query(default=6, ge=1, le=50, description="조회할 도서 개수"),
    db: Session = Depends(get_db),
):
    """큐레이터 추천 도서 조회"""
    books = BookService.get_curator_picks(db, limit)
    return {
        "success": True,
        "data": [serialize_book_summary(book) for book in books],
    }


@router.get("/by-age")
def get_books_by_age(
    age: str = Query(..., description="연령대 (20s, 30s, 40s, 50s)"),
    limit: int = Query(default=4, ge=1, le=50, description="조회할 도서 개수"),
    db: Session = Depends(get_db),
):
    """연령별 추천 도서 조회"""
    allowed_ages = ["20s", "30s", "40s", "50s"]
    if age not in allowed_ages:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid age. Allowed values: {', '.join(allowed_ages)}",
        )

    books = BookService.get_books_by_age(db, age, limit)
    return {
        "success": True,
        "age": age,
        "data": [serialize_book_summary(book) for book in books],
    }

@router.get("/new")
def get_new_books(
    limit: int = Query(default=20, ge=1, le=100, description="조회할 도서 개수"),
    offset: int = Query(default=0, ge=0, description="건너뛸 개수"),
    db: Session = Depends(get_db)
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
        "data": [serialize_book_summary(book) for book in books]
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