"""
문장 SNS API
"""

from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.database import get_db
from app.models.book import Book
from app.models.category import Category
from app.models.sentence_comment import SentenceComment
from app.models.sentence_post_image import SentencePostImage
from app.models.sentence_post import SentencePost
from app.models.sentence_user_action import SentenceUserAction
from app.models.user import User
from app.models.user_follow import UserFollow

router = APIRouter()

DEFAULT_IMAGE = "/src/images/default-profile.svg"
DEFAULT_AVATAR = "/src/images/default-profile.svg"
SENTENCE_UPLOAD_DIR = Path(__file__).resolve().parent.parent.parent.parent / "static" / "sentence-images"


class SentenceCreateRequest(BaseModel):
    book_id: int
    sentence: str = Field(..., min_length=2, max_length=500)
    page_number: Optional[int] = Field(None, ge=1, le=100000)
    thoughts: Optional[str] = Field(None, max_length=300)
    image_url: Optional[str] = Field(None, max_length=500)
    hashtags: List[str] = Field(default_factory=list)
    visibility: str = Field(default="public")


class CountUpdateRequest(BaseModel):
    delta: int = Field(1, ge=-1, le=1)


class SentenceUpdateRequest(BaseModel):
    sentence: str = Field(..., min_length=2, max_length=500)
    thoughts: Optional[str] = Field(None, max_length=300)
    hashtags: List[str] = Field(default_factory=list)
    image_url: Optional[str] = Field(None, max_length=500)


class CommentCreateRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=500)


def to_relative_date_text(created_at: datetime) -> str:
    now = datetime.utcnow()
    diff = now - created_at
    minutes = int(diff.total_seconds() // 60)
    if minutes < 1:
        return "방금 전"
    if minutes < 60:
        return f"{minutes}분 전"
    hours = minutes // 60
    if hours < 24:
        return f"{hours}시간 전"
    days = hours // 24
    if days < 30:
        return f"{days}일 전"
    months = days // 30
    if months < 12:
        return f"{months}개월 전"
    years = months // 12
    return f"{years}년 전"


def normalize_hashtags(raw_tags: List[str]) -> List[str]:
    tags: List[str] = []
    for tag in raw_tags:
        clean = (tag or "").strip()
        if not clean:
            continue
        if not clean.startswith("#"):
            clean = f"#{clean}"
        if clean not in tags:
            tags.append(clean)
    return tags[:5]


def parse_hashtags(raw_hashtags: Optional[str]) -> List[str]:
    if not raw_hashtags:
        return []
    return [tag.strip() for tag in raw_hashtags.split(",") if tag.strip()]


def serialize_comment_item(comment: SentenceComment, request: Request, current_user_id: int):
    profile_image = None
    if getattr(comment.user, "mypage_profile", None):
        profile_image = comment.user.mypage_profile.avatar_url

    return {
        "id": comment.id,
        "content": comment.content,
        "created_at": comment.created_at.isoformat() if comment.created_at else None,
        "date_text": to_relative_date_text(comment.created_at) if comment.created_at else "",
        "author": {
            "id": comment.user.id if comment.user else None,
            "name": f"@{((comment.user.name if comment.user else 'user') or 'user').strip().replace(' ', '_').lower()}",
            "avatar": to_public_image_url(request, profile_image),
        },
        "is_mine": bool(comment.user_id == current_user_id),
    }


def to_static_image_url(request: Request, url_path: str) -> str:
    if not url_path:
        return ""
    if url_path.startswith("http://") or url_path.startswith("https://"):
        return url_path
    if not url_path.startswith("/"):
        url_path = f"/{url_path}"
    return f"{str(request.base_url).rstrip('/')}{url_path}"


def delete_uploaded_sentence_image(image_url: Optional[str]) -> None:
    if not image_url or "/static/sentence-images/" not in image_url:
        return
    try:
        image_name = image_url.split("/static/sentence-images/")[1]
        image_path = SENTENCE_UPLOAD_DIR / image_name
        if image_path.exists():
            image_path.unlink()
    except Exception:
        pass


def normalize_profile_image_url(raw_url: Optional[str]) -> str:
    if not raw_url:
        return DEFAULT_AVATAR
    if "via.placeholder.com" in raw_url:
        return DEFAULT_AVATAR
    return raw_url


def to_public_image_url(request: Request, raw_url: Optional[str]) -> str:
    normalized = normalize_profile_image_url(raw_url)
    if normalized.startswith("/static/"):
        return f"{str(request.base_url).rstrip('/')}{normalized}"
    return normalized


def serialize_sentence_item(post: SentencePost, book: Book, user: User, request: Request):
    hashtags = parse_hashtags(post.hashtags)
    image_row = post.post_image
    profile_image = None
    if getattr(user, "mypage_profile", None):
        profile_image = user.mypage_profile.avatar_url
    return {
        "id": post.id,
        "quote": post.sentence_text,
        "date_text": to_relative_date_text(post.created_at),
        "created_at": post.created_at.isoformat() if post.created_at else None,
        "page_number": post.page_number,
        "thoughts": post.thoughts,
        "image_url": image_row.image_url if image_row else None,
        "book": {
            "id": book.id,
            "title": book.title,
            "author": book.author.replace("^", ", ") if book.author else "",
            "publisher": book.publisher.replace("^", ", ") if book.publisher else "",
            "cover_image": book.cover_image or DEFAULT_IMAGE,
            "category": (book.category_rel.name if getattr(book, "category_rel", None) else None) or book.category or "기타",
        },
        "author": {
            "id": user.id,
            "name": f"@{(user.name or 'user').strip().replace(' ', '_').lower()}",
            "avatar": to_public_image_url(request, profile_image),
        },
        "stats": {
            "likes": post.like_count or 0,
            "comments": post.comment_count or 0,
            "bookmarks": post.bookmark_count or 0,
        },
        "tags": hashtags,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_sentence_post(
    request: SentenceCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """문장 게시글 등록"""

    if request.visibility not in {"public", "followers", "private"}:
        raise HTTPException(status_code=400, detail="Invalid visibility")

    book = db.query(Book).filter(Book.id == request.book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    hashtags = normalize_hashtags(request.hashtags)
    post = SentencePost(
        user_id=current_user.id,
        book_id=request.book_id,
        sentence_text=request.sentence.strip(),
        page_number=request.page_number,
        thoughts=(request.thoughts or "").strip() or None,
        hashtags=",".join(hashtags) if hashtags else None,
        visibility=request.visibility,
    )
    db.add(post)
    db.commit()
    db.refresh(post)

    image_url = getattr(request, "image_url", None)
    if image_url:
        image_row = SentencePostImage(post_id=post.id, image_url=image_url)
        db.add(image_row)
        db.commit()

    return {
        "success": True,
        "message": "Sentence posted successfully",
        "data": {"id": post.id},
    }


@router.get("/{sentence_id}")
def get_sentence_detail(
    sentence_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """문장 SNS 상세 조회"""

    post = (
        db.query(SentencePost)
        .join(Book, SentencePost.book_id == Book.id)
        .join(User, SentencePost.user_id == User.id)
        .filter(SentencePost.id == sentence_id)
        .filter(SentencePost.visibility == "public")
        .first()
    )
    if not post:
        raise HTTPException(status_code=404, detail="Sentence post not found")

    related_rows = (
        db.query(SentencePost)
        .join(Book, SentencePost.book_id == Book.id)
        .join(User, SentencePost.user_id == User.id)
        .filter(SentencePost.visibility == "public")
        .filter(SentencePost.id != post.id)
        .filter(SentencePost.user_id == post.user_id)
        .order_by(SentencePost.created_at.desc(), SentencePost.id.desc())
        .limit(4)
        .all()
    )
    if len(related_rows) < 4:
        extra_rows = (
            db.query(SentencePost)
            .join(Book, SentencePost.book_id == Book.id)
            .join(User, SentencePost.user_id == User.id)
            .filter(SentencePost.visibility == "public")
            .filter(SentencePost.id != post.id)
            .filter(SentencePost.user_id != post.user_id)
            .order_by(SentencePost.created_at.desc(), SentencePost.id.desc())
            .limit(4 - len(related_rows))
            .all()
        )
        related_rows.extend(extra_rows)

    return {
        "success": True,
        "data": {
            "item": serialize_sentence_item(post, post.book, post.user, request),
            "related": [serialize_sentence_item(row, row.book, row.user, request) for row in related_rows],
            "is_mine": bool(current_user.id == post.user_id),
        },
    }


@router.get("")
def get_sentence_feed(
    request: Request,
    sort: str = Query("latest", pattern="^(latest|popular|saved)$"),
    tag: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    limit: int = Query(12, ge=1, le=50),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """문장 SNS 피드 조회 (회원이 작성한 게시글만)"""
    base = (
        db.query(SentencePost)
        .join(Book, SentencePost.book_id == Book.id)
        .join(User, SentencePost.user_id == User.id)
        .outerjoin(Category, Book.category_id == Category.id)
    )
    base = base.filter(SentencePost.visibility == "public")

    tag_value = (tag or "").strip().lstrip("#")
    if tag_value:
        like_tag = f"%#{tag_value}%"
        base = base.filter(SentencePost.hashtags.ilike(like_tag))

    category_value = (category or "").strip()
    if category_value:
        base = base.filter(
            or_(
                Category.name == category_value,
                Book.category == category_value,
            )
        )

    if sort == "latest":
        base = base.order_by(SentencePost.created_at.desc(), SentencePost.id.desc())
    elif sort == "popular":
        base = base.order_by((SentencePost.like_count + SentencePost.comment_count).desc(), SentencePost.created_at.desc())
    else:
        base = base.order_by(SentencePost.bookmark_count.desc(), SentencePost.created_at.desc())

    total = base.count()
    posts = base.offset(offset).limit(limit).all()

    items = [serialize_sentence_item(post, post.book, post.user, request) for post in posts]

    # 트렌딩 태그
    tag_rows = (
        db.query(SentencePost.hashtags)
        .filter(SentencePost.visibility == "public")
        .filter(SentencePost.hashtags.isnot(None))
        .all()
    )
    tag_counter = {}
    for row in tag_rows:
        for raw_tag in (row.hashtags or "").split(","):
            tag_name = raw_tag.strip()
            if not tag_name:
                continue
            tag_counter[tag_name] = tag_counter.get(tag_name, 0) + 1
    trending_tags = [tag_name for tag_name, _ in sorted(tag_counter.items(), key=lambda x: x[1], reverse=True)[:4]]

    # 카테고리 목록
    category_rows = (
        db.query(Category.name)
        .join(Book, Book.category_id == Category.id)
        .join(SentencePost, SentencePost.book_id == Book.id)
        .filter(SentencePost.visibility == "public")
        .group_by(Category.name)
        .order_by(Category.name.asc())
        .all()
    )
    text_category_rows = (
        db.query(Book.category)
        .join(SentencePost, SentencePost.book_id == Book.id)
        .filter(SentencePost.visibility == "public")
        .filter(Book.category.isnot(None))
        .group_by(Book.category)
        .order_by(Book.category.asc())
        .all()
    )
    categories_set = set()
    for row in category_rows:
        if row.name:
            categories_set.add(row.name)
    for row in text_category_rows:
        if row.category:
            categories_set.add(row.category)
    categories = sorted(list(categories_set))

    week_start = datetime.utcnow() - timedelta(days=7)
    weekly_feature_row = (
        db.query(SentencePost)
        .join(Book, SentencePost.book_id == Book.id)
        .join(User, SentencePost.user_id == User.id)
        .filter(SentencePost.visibility == "public")
        .filter(SentencePost.created_at.isnot(None))
        .filter(SentencePost.created_at >= week_start)
        .order_by(SentencePost.like_count.desc(), SentencePost.comment_count.desc(), SentencePost.created_at.desc())
        .first()
    )
    if not weekly_feature_row:
        weekly_feature_row = (
            db.query(SentencePost)
            .join(Book, SentencePost.book_id == Book.id)
            .join(User, SentencePost.user_id == User.id)
            .filter(SentencePost.visibility == "public")
            .order_by(SentencePost.like_count.desc(), SentencePost.comment_count.desc(), SentencePost.created_at.desc())
            .first()
        )
    feature = (
        serialize_sentence_item(weekly_feature_row, weekly_feature_row.book, weekly_feature_row.user, request)
        if weekly_feature_row
        else None
    )

    return {
        "success": True,
        "data": {
            "feature": feature,
            "items": items,
            "trending_tags": trending_tags,
            "categories": categories,
            "total": total,
            "sort": sort,
            "tag": f"#{tag_value}" if tag_value else None,
            "category": category_value or None,
        },
    }


@router.post("/{sentence_id}/like")
def update_sentence_like(
    sentence_id: int,
    request: CountUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = db.query(SentencePost).filter(SentencePost.id == sentence_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Sentence post not found")

    post.like_count = max(0, (post.like_count or 0) + request.delta)
    if request.delta > 0:
        db.add(
            SentenceUserAction(
                user_id=current_user.id,
                post_id=post.id,
                action_type="like",
            )
        )
    db.commit()
    db.refresh(post)
    return {"success": True, "data": {"likes": post.like_count}}


@router.post("/{sentence_id}/bookmark")
def update_sentence_bookmark(
    sentence_id: int,
    request: CountUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = db.query(SentencePost).filter(SentencePost.id == sentence_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Sentence post not found")

    post.bookmark_count = max(0, (post.bookmark_count or 0) + request.delta)
    if request.delta > 0:
        db.add(
            SentenceUserAction(
                user_id=current_user.id,
                post_id=post.id,
                action_type="bookmark",
            )
        )
    db.commit()
    db.refresh(post)
    return {"success": True, "data": {"bookmarks": post.bookmark_count}}


@router.post("/{sentence_id}/share")
def share_sentence_post(
    sentence_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = db.query(SentencePost).filter(SentencePost.id == sentence_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Sentence post not found")
    return {"success": True, "data": {"id": sentence_id}}


@router.post("/images/upload")
async def upload_sentence_image(
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="Only image files are allowed")

    SENTENCE_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "").suffix.lower() or ".jpg"
    safe_suffix = suffix if suffix in {".jpg", ".jpeg", ".png", ".webp", ".gif"} else ".jpg"
    filename = f"{current_user.id}_{uuid4().hex}{safe_suffix}"
    save_path = SENTENCE_UPLOAD_DIR / filename

    file_bytes = await file.read()
    if len(file_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Image size must be 10MB or less")

    with open(save_path, "wb") as f:
        f.write(file_bytes)

    url_path = f"/static/sentence-images/{filename}"
    return {"success": True, "data": {"image_url": to_static_image_url(request, url_path), "path": url_path}}


@router.delete("/{sentence_id}")
def delete_sentence_post(
    sentence_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = db.query(SentencePost).filter(SentencePost.id == sentence_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Sentence post not found")
    if post.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="No permission to delete this post")

    db.query(SentenceComment).filter(SentenceComment.post_id == sentence_id).delete()
    image_row = db.query(SentencePostImage).filter(SentencePostImage.post_id == sentence_id).first()
    if image_row:
        delete_uploaded_sentence_image(image_row.image_url)
        db.delete(image_row)

    db.delete(post)
    db.commit()
    return {"success": True, "message": "Sentence post deleted"}


@router.put("/{sentence_id}")
def update_sentence_post(
    sentence_id: int,
    request: SentenceUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = db.query(SentencePost).filter(SentencePost.id == sentence_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Sentence post not found")
    if post.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="No permission to update this post")

    post.sentence_text = request.sentence.strip()
    post.thoughts = (request.thoughts or "").strip() or None
    normalized = normalize_hashtags(request.hashtags or [])
    post.hashtags = ",".join(normalized) if normalized else None

    image_row = db.query(SentencePostImage).filter(SentencePostImage.post_id == sentence_id).first()
    fields_set = getattr(request, "model_fields_set", None) or getattr(request, "__fields_set__", set())
    image_url_provided = "image_url" in fields_set
    if image_url_provided:
        next_image_url = (request.image_url or "").strip() or None
        prev_image_url = image_row.image_url if image_row else None

        if next_image_url:
            if image_row:
                image_row.image_url = next_image_url
            else:
                image_row = SentencePostImage(post_id=post.id, image_url=next_image_url)
                db.add(image_row)

            if prev_image_url and prev_image_url != next_image_url:
                delete_uploaded_sentence_image(prev_image_url)
        elif image_row:
            delete_uploaded_sentence_image(prev_image_url)
            db.delete(image_row)

    db.commit()
    db.refresh(post)
    return {"success": True, "data": {"id": post.id}}


@router.get("/{sentence_id}/comments")
def get_sentence_comments(
    sentence_id: int,
    request: Request,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = db.query(SentencePost).filter(SentencePost.id == sentence_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Sentence post not found")

    base = (
        db.query(SentenceComment)
        .join(User, SentenceComment.user_id == User.id)
        .filter(SentenceComment.post_id == sentence_id)
        .order_by(SentenceComment.created_at.desc(), SentenceComment.id.desc())
    )
    total = base.count()
    rows = base.offset(offset).limit(limit).all()
    return {
        "success": True,
        "data": {
            "items": [serialize_comment_item(row, request, current_user.id) for row in rows],
            "total": total,
        },
    }


@router.post("/{sentence_id}/comments")
def create_sentence_comment(
    sentence_id: int,
    request: Request,
    payload: CommentCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = db.query(SentencePost).filter(SentencePost.id == sentence_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Sentence post not found")

    comment = SentenceComment(
        post_id=sentence_id,
        user_id=current_user.id,
        content=payload.content.strip(),
    )
    db.add(comment)
    post.comment_count = (post.comment_count or 0) + 1
    db.commit()
    db.refresh(comment)
    return {"success": True, "data": serialize_comment_item(comment, request, current_user.id)}


@router.delete("/{sentence_id}/comments/{comment_id}")
def delete_sentence_comment(
    sentence_id: int,
    comment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    post = db.query(SentencePost).filter(SentencePost.id == sentence_id).first()
    if not post:
        raise HTTPException(status_code=404, detail="Sentence post not found")

    comment = (
        db.query(SentenceComment)
        .filter(SentenceComment.id == comment_id, SentenceComment.post_id == sentence_id)
        .first()
    )
    if not comment:
        raise HTTPException(status_code=404, detail="Comment not found")
    if comment.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="No permission to delete this comment")

    db.delete(comment)
    post.comment_count = max(0, (post.comment_count or 0) - 1)
    db.commit()
    return {"success": True, "data": {"id": comment_id}}


@router.post("/users/{user_id}/follow")
def toggle_follow_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.id == user_id:
        raise HTTPException(status_code=400, detail="Cannot follow yourself")

    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    row = (
        db.query(UserFollow)
        .filter(UserFollow.follower_id == current_user.id, UserFollow.following_id == user_id)
        .first()
    )
    following = False
    if row:
        db.delete(row)
        following = False
    else:
        db.add(UserFollow(follower_id=current_user.id, following_id=user_id))
        following = True
    db.commit()

    followers_count = db.query(UserFollow).filter(UserFollow.following_id == user_id).count()
    return {"success": True, "data": {"following": following, "followers_count": followers_count}}


@router.get("/users/{user_id}/follow-status")
def get_follow_status(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    followers_count = db.query(UserFollow).filter(UserFollow.following_id == user_id).count()
    if current_user.id == user_id:
        return {"success": True, "data": {"following": False, "followers_count": followers_count, "self": True}}

    following = (
        db.query(UserFollow)
        .filter(UserFollow.follower_id == current_user.id, UserFollow.following_id == user_id)
        .first()
        is not None
    )
    return {"success": True, "data": {"following": following, "followers_count": followers_count, "self": False}}
