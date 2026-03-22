from collections import Counter
from datetime import date
from pathlib import Path
from uuid import uuid4
from typing import Any, Dict, List

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.database import get_db
from app.models.book import Book
from app.models.book_review import BookReview
from app.models.mypage_profile import MyPageProfile
from app.models.mypage_setting import MyPageSetting
from app.models.recommendation_history import RecommendationHistory
from app.models.sentence_comment import SentenceComment
from app.models.sentence_post import SentencePost
from app.models.sentence_user_action import SentenceUserAction
from app.models.user import User
from app.models.user_follow import UserFollow
from app.models.user_phone_number import UserPhoneNumber
from app.models.wishlist import Wishlist
from app.services.object_storage_service import object_storage_service
from app.services.personalization_consent_service import (
    PersonalizationConsentService,
    CONSENT_AGREED,
)

router = APIRouter()

DEFAULT_IMAGE = "https://via.placeholder.com/150x220/e0e0e0/999999?text=No+Image"
DEFAULT_PROFILE_IMAGE = (
    "/src/images/default-profile.svg"
)
PROFILE_UPLOAD_DIR = Path(__file__).resolve().parent.parent.parent.parent / "static" / "profile-images"
PROFILE_UPLOAD_URL_PREFIX = "/static/profile-images"
ALLOWED_PROFILE_GENDERS = {"male", "female"}


class ProfileUpdateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    nickname: str | None = Field(default=None, max_length=100)
    phone_number: str | None = Field(default=None, max_length=20)
    birth_date: date
    gender: str = Field(..., min_length=1, max_length=20)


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


def normalize_phone_number(phone_number: str | None) -> str | None:
    raw = (phone_number or "").strip()
    if not raw:
        return None

    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) < 9 or len(digits) > 15:
        raise HTTPException(status_code=400, detail="전화번호 형식이 올바르지 않습니다.")
    return digits


def normalize_gender(gender: str | None) -> str:
    value = (gender or "").strip().lower()
    if value not in ALLOWED_PROFILE_GENDERS:
        raise HTTPException(status_code=400, detail="성별 값이 올바르지 않습니다.")
    return value


def is_required_profile_complete(user: User, profile: MyPageProfile | None) -> bool:
    if not (user.name or "").strip():
        return False
    if not profile or not profile.birth_date:
        return False
    return (profile.gender or "").strip().lower() in ALLOWED_PROFILE_GENDERS


def to_public_image_url(request: Request, avatar_url: str) -> str:
    normalized = normalize_avatar_url(avatar_url)
    if normalized.startswith("/static/"):
        return f"{str(request.base_url).rstrip('/')}{normalized}"
    return normalized


def build_review_items(db: Session, review_rows: List[BookReview]) -> List[Dict[str, Any]]:
    book_ids = [row.book_id for row in review_rows if row.book_id]
    books = db.query(Book).filter(Book.id.in_(book_ids)).all() if book_ids else []
    book_map = {book.id: book for book in books}

    review_items: List[Dict[str, Any]] = []
    for row in review_rows:
        book = book_map.get(row.book_id)
        rating = int(row.rating or 0)
        rating_badge = f"별점 {rating}점" if rating > 0 else "리뷰"
        title = (row.title or "").strip()
        content = (row.content or "").strip()
        summary_source = content or title

        review_items.append(
            {
                "id": row.id,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "message": title,
                "summary": summary_source[:220] if summary_source else "",
                "theme": rating_badge,
                "rating": rating,
                "book": serialize_book(book) if book else None,
            }
        )

    return review_items


def shorten_text(text: str | None, limit: int = 80) -> str:
    value = (text or "").strip()
    if not value:
        return ""
    if len(value) <= limit:
        return value
    return f"{value[:limit - 1]}…"


def build_sns_activity_records(db: Session, user_id: int, limit: int = 10) -> List[Dict[str, Any]]:
    posts = (
        db.query(SentencePost)
        .filter(SentencePost.user_id == user_id)
        .order_by(SentencePost.created_at.desc(), SentencePost.id.desc())
        .limit(40)
        .all()
    )
    comments = (
        db.query(SentenceComment)
        .filter(SentenceComment.user_id == user_id)
        .order_by(SentenceComment.created_at.desc(), SentenceComment.id.desc())
        .limit(40)
        .all()
    )
    actions = (
        db.query(SentenceUserAction)
        .filter(SentenceUserAction.user_id == user_id)
        .filter(SentenceUserAction.action_type.in_(["like", "bookmark"]))
        .order_by(SentenceUserAction.created_at.desc(), SentenceUserAction.id.desc())
        .limit(80)
        .all()
    )

    timeline: List[tuple] = []

    for post in posts:
        created_at = post.created_at
        if not created_at:
            continue
        book_title = post.book.title if post.book else "문장 SNS"
        message = shorten_text(post.sentence_text, 72)
        timeline.append(
            (
                created_at,
                {
                    "id": f"post-{post.id}",
                    "created_at": created_at.isoformat(),
                    "activity_type": "post",
                    "activity_label": "글 작성",
                    "message": message or f"{book_title} 문장을 작성했습니다.",
                    "sentence_id": post.id,
                },
            )
        )

    for comment in comments:
        created_at = comment.created_at
        if not created_at:
            continue
        message = shorten_text(comment.content, 72)
        timeline.append(
            (
                created_at,
                {
                    "id": f"comment-{comment.id}",
                    "created_at": created_at.isoformat(),
                    "activity_type": "comment",
                    "activity_label": "댓글 등록",
                    "message": message or "문장 SNS에 댓글을 등록했습니다.",
                    "sentence_id": comment.post_id,
                },
            )
        )

    for action in actions:
        created_at = action.created_at
        if not created_at:
            continue
        if action.action_type == "like":
            activity_label = "좋아요"
        else:
            activity_label = "저장"

        post_sentence = action.post.sentence_text if action.post else ""
        message = shorten_text(post_sentence, 72)
        default_message = f"문장 SNS 글에 {activity_label}를 남겼습니다."
        timeline.append(
            (
                created_at,
                {
                    "id": f"{action.action_type}-{action.id}",
                    "created_at": created_at.isoformat(),
                    "activity_type": action.action_type,
                    "activity_label": activity_label,
                    "message": message or default_message,
                    "sentence_id": action.post_id,
                },
            )
        )

    timeline.sort(key=lambda row: row[0], reverse=True)
    return [row[1] for row in timeline[:limit]]


@router.get("/overview")
def get_mypage_overview(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    consent_row = PersonalizationConsentService.get_or_create(db, current_user.id)
    consent_status = (consent_row.consent_status or "pending").strip().lower()
    if consent_status not in {"pending", "agreed", "declined"}:
        consent_status = "pending"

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
    followers_total = db.query(UserFollow).filter(UserFollow.following_id == current_user.id).count()
    following_total = db.query(UserFollow).filter(UserFollow.follower_id == current_user.id).count()

    review_rows = (
        db.query(BookReview)
        .filter(BookReview.user_id == current_user.id)
        .order_by(BookReview.created_at.desc(), BookReview.id.desc())
        .limit(12)
        .all()
    )
    reviews_total = (
        db.query(BookReview)
        .filter(BookReview.user_id == current_user.id)
        .count()
    )

    review_items = build_review_items(db, review_rows)
    record_items = build_sns_activity_records(db, current_user.id, 20)
    theme_counter = Counter()

    history_rows = (
        db.query(RecommendationHistory)
        .filter(RecommendationHistory.user_id == current_user.id)
        .order_by(RecommendationHistory.created_at.desc())
        .limit(30)
        .all()
    )

    for row in history_rows:
        theme = row.theme or "growth"
        theme_counter[theme] += 1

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
                "nickname": current_user.nickname,
                "email": current_user.email,
                "phone_number": current_user.phone_number_row.phone_number if current_user.phone_number_row else None,
                "birth_date": user_profile.birth_date.isoformat() if user_profile.birth_date else None,
                "gender": user_profile.gender,
                "profile_completed": is_required_profile_complete(current_user, user_profile),
                "profile_image": to_public_image_url(request, user_profile.avatar_url or ""),
                "joined_at": current_user.created_at.isoformat()
                if current_user.created_at
                else None,
            },
            "stats": {
                "followers": followers_total,
                "reviews": reviews_total,
                "wishlist": wishlist_total,
                "following": following_total,
            },
            "recent_reviews": review_items[:6],
            "recent_wishlist": wishlist_books,
            "reading_records": record_items,
            "analysis": {
                "theme_distribution": theme_distribution,
                "note": "독서 성향 분석은 추천 히스토리를 기반으로 계산됩니다.",
            },
            "personalization_consent": {
                "status": consent_status,
                "can_use_personalization": consent_status == CONSENT_AGREED,
                "consented_at": consent_row.consented_at.isoformat() if consent_row.consented_at else None,
                "declined_at": consent_row.declined_at.isoformat() if consent_row.declined_at else None,
                "updated_at": consent_row.updated_at.isoformat() if consent_row.updated_at else None,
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
        db.query(BookReview)
        .filter(BookReview.user_id == current_user.id)
        .count()
    )
    reviews = (
        db.query(BookReview)
        .filter(BookReview.user_id == current_user.id)
        .order_by(BookReview.created_at.desc(), BookReview.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    total_pages = (total + limit - 1) // limit if total else 0
    return {
        "success": True,
        "data": {
            "items": build_review_items(db, reviews),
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

    current_user.nickname = (request.nickname or "").strip() or None
    normalized_phone = normalize_phone_number(request.phone_number)
    normalized_gender = normalize_gender(request.gender)
    user_profile = get_or_create_user_profile(db, current_user.id)
    user_profile.birth_date = request.birth_date
    user_profile.gender = normalized_gender

    phone_row = db.query(UserPhoneNumber).filter(UserPhoneNumber.user_id == current_user.id).first()
    if normalized_phone:
        duplicate_phone = (
            db.query(UserPhoneNumber)
            .filter(UserPhoneNumber.phone_number == normalized_phone)
            .filter(UserPhoneNumber.user_id != current_user.id)
            .first()
        )
        if duplicate_phone:
            raise HTTPException(status_code=400, detail="이미 사용 중인 전화번호입니다.")

        if phone_row:
            phone_row.phone_number = normalized_phone
        else:
            db.add(UserPhoneNumber(user_id=current_user.id, phone_number=normalized_phone))
    elif phone_row:
        db.delete(phone_row)

    db.add(current_user)
    db.add(user_profile)
    db.commit()
    db.refresh(current_user)
    db.refresh(user_profile)

    return {
        "success": True,
        "message": "프로필이 수정되었습니다.",
        "data": {
            "id": current_user.id,
            "name": current_user.name,
            "nickname": current_user.nickname,
            "email": current_user.email,
            "phone_number": normalized_phone,
            "birth_date": user_profile.birth_date.isoformat() if user_profile.birth_date else None,
            "gender": user_profile.gender,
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

    user_profile = get_or_create_user_profile(db, current_user.id)
    previous_avatar_url = user_profile.avatar_url
    avatar_path = object_storage_service.upload_bytes(
        content=content,
        object_key=f"profile-images/user-{current_user.id}-{uuid4().hex}{extension}",
        content_type=file.content_type,
        local_dir=PROFILE_UPLOAD_DIR,
        local_url_prefix=PROFILE_UPLOAD_URL_PREFIX,
    )
    user_profile.avatar_url = avatar_path
    db.add(user_profile)
    db.commit()
    db.refresh(user_profile)

    if previous_avatar_url and previous_avatar_url not in {DEFAULT_PROFILE_IMAGE, avatar_path}:
        object_storage_service.delete_by_url(
            previous_avatar_url,
            local_dir=PROFILE_UPLOAD_DIR,
            local_url_prefix=PROFILE_UPLOAD_URL_PREFIX,
        )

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
