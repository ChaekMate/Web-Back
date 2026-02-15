from collections import Counter
from pathlib import Path
from uuid import uuid4
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.database import get_db
from app.models.book import Book
from app.models.mypage_profile import MyPageProfile
from app.models.mypage_setting import MyPageSetting
from app.models.recommendation_history import RecommendationHistory
from app.models.user import User
from app.models.wishlist import Wishlist

router = APIRouter()

DEFAULT_IMAGE = "https://via.placeholder.com/150x220/e0e0e0/999999?text=No+Image"
DEFAULT_PROFILE_IMAGE = (
    "/src/images/default-profile.svg"
)
PROFILE_UPLOAD_DIR = Path(__file__).resolve().parent.parent.parent.parent / "static" / "profile-images"


class ProfileUpdateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)


class SettingsUpdateRequest(BaseModel):
    email_notice: bool
    sms_notice: bool
    marketing_notice: bool


class AvatarUpdateRequest(BaseModel):
    avatar_url: str = Field(..., min_length=1, max_length=500)


def serialize_book(book: Book) -> Dict[str, Any]:
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else "",
        "publisher": book.publisher.replace("^", ", ") if book.publisher else "",
        "cover_image": book.cover_image or DEFAULT_IMAGE,
        "price": book.price,
        "rating": book.rating,
    }


def get_or_create_user_settings(db: Session, user_id: int) -> MyPageSetting:
    settings = db.query(MyPageSetting).filter(MyPageSetting.user_id == user_id).first()
    if settings:
        return settings

    settings = MyPageSetting(user_id=user_id)
    db.add(settings)
    db.commit()
    db.refresh(settings)
    return settings


def get_or_create_user_profile(db: Session, user_id: int) -> MyPageProfile:
    profile = db.query(MyPageProfile).filter(MyPageProfile.user_id == user_id).first()
    if profile:
        return profile

    profile = MyPageProfile(user_id=user_id, avatar_url=DEFAULT_PROFILE_IMAGE)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return profile


def normalize_avatar_url(avatar_url: str | None) -> str:
    if not avatar_url:
        return DEFAULT_PROFILE_IMAGE
    if "via.placeholder.com" in avatar_url:
        return DEFAULT_PROFILE_IMAGE
    return avatar_url


def to_public_image_url(request: Request, avatar_url: str) -> str:
    normalized = normalize_avatar_url(avatar_url)
    if normalized.startswith("/static/"):
        return f"{str(request.base_url).rstrip('/')}{normalized}"
    return normalized


def build_review_items(db: Session, history_rows: List[RecommendationHistory]) -> List[Dict[str, Any]]:
    first_book_ids: List[int] = []
    for row in history_rows:
        if not row.recommended_book_ids:
            continue
        first_id = (row.recommended_book_ids.split(",")[0] or "").strip()
        if first_id.isdigit():
            first_book_ids.append(int(first_id))

    books = db.query(Book).filter(Book.id.in_(first_book_ids)).all() if first_book_ids else []
    book_map = {book.id: book for book in books}

    review_items: List[Dict[str, Any]] = []
    for row in history_rows:
        theme = row.theme or "growth"
        first_book = None
        if row.recommended_book_ids:
            first_id = (row.recommended_book_ids.split(",")[0] or "").strip()
            if first_id.isdigit():
                first_book = book_map.get(int(first_id))

        review_items.append(
            {
                "id": row.id,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "message": row.user_message,
                "summary": row.ai_response[:220] if row.ai_response else "",
                "theme": theme,
                "book": serialize_book(first_book) if first_book else None,
            }
        )

    return review_items


@router.get("/overview")
def get_mypage_overview(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user_settings = get_or_create_user_settings(db, current_user.id)
    user_profile = get_or_create_user_profile(db, current_user.id)

    wishlist_rows = (
        db.query(Wishlist)
        .filter(Wishlist.user_id == current_user.id)
        .order_by(Wishlist.created_at.desc())
        .limit(8)
        .all()
    )
    wishlist_books = [serialize_book(row.book) for row in wishlist_rows if row.book]
    wishlist_total = db.query(Wishlist).filter(Wishlist.user_id == current_user.id).count()

    history_rows = (
        db.query(RecommendationHistory)
        .filter(RecommendationHistory.user_id == current_user.id)
        .order_by(RecommendationHistory.created_at.desc())
        .limit(12)
        .all()
    )
    history_total = (
        db.query(RecommendationHistory)
        .filter(RecommendationHistory.user_id == current_user.id)
        .count()
    )

    review_items = build_review_items(db, history_rows)
    record_items: List[Dict[str, Any]] = []
    theme_counter = Counter()

    for index, row in enumerate(history_rows):
        theme = row.theme or "growth"
        theme_counter[theme] += 1
        record_items.append(
            {
                "id": review_items[index]["id"],
                "created_at": review_items[index]["created_at"],
                "theme": theme,
                "message": row.user_message,
            }
        )

    total_theme = sum(theme_counter.values()) or 1
    theme_distribution = [
        {
            "label": "WORK",
            "value": round(theme_counter.get("work", 0) / total_theme * 100),
        },
        {
            "label": "HEALING",
            "value": round(theme_counter.get("healing", 0) / total_theme * 100),
        },
        {
            "label": "GROWTH",
            "value": round(theme_counter.get("growth", 0) / total_theme * 100),
        },
        {
            "label": "GOALS",
            "value": round(theme_counter.get("goals", 0) / total_theme * 100),
        },
    ]

    return {
        "success": True,
        "data": {
            "profile": {
                "id": current_user.id,
                "name": current_user.name,
                "email": current_user.email,
                "profile_image": to_public_image_url(request, user_profile.avatar_url or ""),
                "joined_at": current_user.created_at.isoformat()
                if current_user.created_at
                else None,
            },
            "stats": {
                "reviews": history_total,
                "wishlist": wishlist_total,
                "following": 0,
            },
            "recent_reviews": review_items[:6],
            "recent_wishlist": wishlist_books,
            "reading_records": record_items[:10],
            "analysis": {
                "theme_distribution": theme_distribution,
                "note": "독서 성향 분석은 추천 히스토리를 기반으로 계산됩니다.",
            },
            "settings": {
                "email_notice": user_settings.email_notice,
                "sms_notice": user_settings.sms_notice,
                "marketing_notice": user_settings.marketing_notice,
            },
        },
    }


@router.get("/reviews")
def get_mypage_reviews(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=6, ge=1, le=30),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    offset = (page - 1) * limit
    total = (
        db.query(RecommendationHistory)
        .filter(RecommendationHistory.user_id == current_user.id)
        .count()
    )
    histories = (
        db.query(RecommendationHistory)
        .filter(RecommendationHistory.user_id == current_user.id)
        .order_by(RecommendationHistory.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    total_pages = (total + limit - 1) // limit if total else 0
    return {
        "success": True,
        "data": {
            "items": build_review_items(db, histories),
            "pagination": {
                "page": page,
                "limit": limit,
                "total": total,
                "total_pages": total_pages,
                "has_prev": page > 1,
                "has_next": page < total_pages,
            },
        },
    }


@router.get("/wishlist")
def get_mypage_wishlist(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=8, ge=1, le=40),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    offset = (page - 1) * limit
    total = db.query(Wishlist).filter(Wishlist.user_id == current_user.id).count()
    wishlist_rows = (
        db.query(Wishlist)
        .filter(Wishlist.user_id == current_user.id)
        .order_by(Wishlist.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    total_pages = (total + limit - 1) // limit if total else 0
    return {
        "success": True,
        "data": {
            "items": [serialize_book(row.book) for row in wishlist_rows if row.book],
            "pagination": {
                "page": page,
                "limit": limit,
                "total": total,
                "total_pages": total_pages,
                "has_prev": page > 1,
                "has_next": page < total_pages,
            },
        },
    }


@router.patch("/profile")
def update_mypage_profile(
    request: ProfileUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    current_user.name = request.name.strip()
    if not current_user.name:
        raise HTTPException(status_code=400, detail="이름은 비어 있을 수 없습니다.")

    db.add(current_user)
    db.commit()
    db.refresh(current_user)

    return {
        "success": True,
        "message": "프로필이 수정되었습니다.",
        "data": {
            "id": current_user.id,
            "name": current_user.name,
            "email": current_user.email,
        },
    }


@router.patch("/avatar")
def update_mypage_avatar(
    http_request: Request,
    avatar_request: AvatarUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    avatar_url = avatar_request.avatar_url.strip()
    if not avatar_url:
        raise HTTPException(status_code=400, detail="프로필 이미지 URL이 비어 있습니다.")
    if not (
        avatar_url.startswith("http://")
        or avatar_url.startswith("https://")
        or avatar_url.startswith("/")
    ):
        raise HTTPException(
            status_code=400,
            detail="프로필 이미지 URL 형식이 올바르지 않습니다.",
        )

    user_profile = get_or_create_user_profile(db, current_user.id)
    user_profile.avatar_url = normalize_avatar_url(avatar_url)
    db.add(user_profile)
    db.commit()
    db.refresh(user_profile)

    return {
        "success": True,
        "message": "프로필 사진이 수정되었습니다.",
        "data": {"profile_image": to_public_image_url(http_request, user_profile.avatar_url or "")},
    }


@router.post("/avatar/upload")
async def upload_mypage_avatar(
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="이미지 파일만 업로드할 수 있습니다.")

    extension = Path(file.filename or "").suffix.lower()
    if extension not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        raise HTTPException(status_code=400, detail="지원하지 않는 이미지 형식입니다.")

    content = await file.read()
    max_bytes = 5 * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(status_code=400, detail="이미지 파일 크기는 5MB 이하만 가능합니다.")

    PROFILE_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"user-{current_user.id}-{uuid4().hex}{extension}"
    save_path = PROFILE_UPLOAD_DIR / filename
    with open(save_path, "wb") as image_file:
        image_file.write(content)

    avatar_path = f"/static/profile-images/{filename}"
    user_profile = get_or_create_user_profile(db, current_user.id)
    user_profile.avatar_url = avatar_path
    db.add(user_profile)
    db.commit()
    db.refresh(user_profile)

    return {
        "success": True,
        "message": "프로필 사진이 업로드되었습니다.",
        "data": {"profile_image": to_public_image_url(request, user_profile.avatar_url or "")},
    }


@router.patch("/settings")
def update_mypage_settings(
    request: SettingsUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user_settings = get_or_create_user_settings(db, current_user.id)
    user_settings.email_notice = request.email_notice
    user_settings.sms_notice = request.sms_notice
    user_settings.marketing_notice = request.marketing_notice

    db.add(user_settings)
    db.commit()
    db.refresh(user_settings)

    return {
        "success": True,
        "message": "설정이 저장되었습니다.",
        "data": {
            "email_notice": user_settings.email_notice,
            "sms_notice": user_settings.sms_notice,
            "marketing_notice": user_settings.marketing_notice,
        },
    }
