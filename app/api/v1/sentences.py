"""
문장 SNS API
"""

from datetime import datetime, timedelta
import hashlib
from pathlib import Path
import re
from typing import Dict, List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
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
from app.models.mypage_profile import MyPageProfile
from app.services.ai_feature_service import AIFeatureService
from app.services.notification_service import (
    create_follow_notification,
    create_sentence_bookmark_notification,
    create_sentence_comment_notification,
    create_sentence_comment_reply_notification,
    create_sentence_like_notification,
)

router = APIRouter()

DEFAULT_IMAGE = "/src/images/default-profile.svg"
DEFAULT_AVATAR = "/src/images/default-profile.svg"
SENTENCE_UPLOAD_DIR = Path(__file__).resolve().parent.parent.parent.parent / "static" / "sentence-images"
SENTENCE_AI_COMMENT_CACHE_TTL = timedelta(minutes=40)
SENTENCE_AI_COMMENT_CACHE_VERSION = "v2"
_sentence_ai_comment_cache: Dict[str, tuple[datetime, dict]] = {}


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


class SentenceAICommentRequest(BaseModel):
    sentence: str = Field(..., min_length=1, max_length=500)
    thoughts: Optional[str] = Field(None, max_length=300)
    tags: List[str] = Field(default_factory=list)
    book_id: Optional[int] = Field(None, ge=1)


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


def _normalize_one_line(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    return cleaned


def _extract_labeled_fields(raw_text: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
    if not raw_text:
        return None, None, None
    pattern = re.compile(
        r"감정\s*=\s*([^;\n]+)\s*;\s*주제\s*=\s*([^;\n]+)\s*;\s*코멘트\s*=\s*(.+)$",
        re.IGNORECASE,
    )
    match = pattern.search(raw_text.strip())
    if not match:
        return None, None, None
    emotion = _normalize_one_line(match.group(1))
    topic = _normalize_one_line(match.group(2))
    comment = _normalize_one_line(match.group(3))
    return emotion or None, topic or None, comment or None


def _pick_label_by_keywords(text: str, keyword_map: Dict[str, List[str]], default_label: str) -> str:
    normalized = (text or "").lower()
    best_label = default_label
    best_score = 0
    for label, keywords in keyword_map.items():
        score = 0
        for keyword in keywords:
            if keyword in normalized:
                score += 1
        if score > best_score:
            best_score = score
            best_label = label
    return best_label


def _infer_sentence_emotion_label(text: str) -> str:
    emotion_keywords: Dict[str, List[str]] = {
        "위로": ["위로", "치유", "평온", "따뜻", "안정", "괜찮", "회복"],
        "불안": ["불안", "초조", "걱정", "두렵", "막막", "긴장"],
        "희망": ["희망", "용기", "가능", "해낼", "도전", "시작"],
        "성찰": ["돌아보", "성찰", "깨달", "질문", "의미", "본질"],
        "애정": ["사랑", "그리움", "애정", "엄마", "가족", "친구"],
        "동기": ["성장", "목표", "습관", "실천", "집중", "성과"],
    }
    return _pick_label_by_keywords(text, emotion_keywords, "성찰")


def _infer_sentence_topic_label(text: str, book: Optional[Book]) -> str:
    topic_keywords: Dict[str, List[str]] = {
        "관계": ["관계", "사람", "친구", "가족", "연인", "대화", "소통", "갈등"],
        "성장": ["성장", "변화", "도전", "목표", "습관", "학습"],
        "위로": ["힐링", "위로", "불안", "상처", "회복", "감정"],
        "일과 삶": ["일", "업무", "커리어", "회사", "직장", "성과"],
        "인생": ["삶", "인생", "시간", "존재", "의미", "선택"],
    }
    inferred = _pick_label_by_keywords(text, topic_keywords, "인생")
    if inferred != "인생":
        return inferred

    theme = (book.theme or "").strip().lower() if book else ""
    theme_map = {
        "work": "일과 삶",
        "growth": "성장",
        "goals": "성장",
        "healing": "위로",
    }
    return theme_map.get(theme, inferred)


def _build_fallback_sentence_comment(emotion_label: str, topic_label: str, sentence_text: str) -> str:
    core = _normalize_one_line(sentence_text.replace('"', "").strip())
    if len(core) > 26:
        core = f"{core[:26]}..."
    templates: Dict[str, List[str]] = {
        "위로": [
            f"문장 전체가 차분하게 마음을 다독이는 결이라, 읽고 나면 숨이 조금 고르게 돼요.",
            f"지친 감정을 눌러주기보다 천천히 받아내는 느낌이 강해서 위로의 결이 자연스럽게 남아요.",
            f"'{core}'라는 표현이 급한 마음을 낮춰줘서, 하루 끝에 다시 펼치기 좋은 톤이에요.",
        ],
        "불안": [
            f"불안의 결을 그대로 드러내서 오히려 지금 상태를 정확히 바라보게 해주는 문장이에요.",
            f"감정을 숨기지 않고 정면으로 다뤄서, 막연한 초조함을 구체적인 생각으로 바꿔줘요.",
            f"'{core}'의 긴장감이 현재 고민과 맞닿아 있어서 공감도가 높게 읽혀요.",
        ],
        "희망": [
            f"단정하지 않으면서도 앞으로 나아갈 힘을 건네는 톤이라, 희망의 무게가 가볍고 좋아요.",
            f"지금 자리에서 한 걸음만 움직여보게 만드는 문장이라 동력이 또렷하게 살아나요.",
            f"'{core}'는 현실감 안에서 가능성을 말해줘서, 막연함보다 실행 쪽으로 마음이 기울어요.",
        ],
        "애정": [
            f"관계의 온도를 섬세하게 건드리는 문장이라, 읽는 사람마다 자기 장면이 떠오를 것 같아요.",
            f"가까운 사람과의 거리감을 다시 생각하게 만들어서, 짧지만 여운이 오래 남아요.",
            f"'{core}'가 감정의 결을 과장 없이 보여줘서 오히려 더 진하게 다가와요.",
        ],
        "동기": [
            f"다짐을 과하게 끌어올리기보다 방향을 또렷하게 잡아줘서 실천 연결이 쉬운 문장이에요.",
            f"목표를 추상적으로 두지 않고 오늘 행동으로 내려오게 만드는 힘이 보여요.",
            f"'{core}'는 읽고 끝나지 않고 바로 적용 포인트를 떠오르게 하는 타입이에요.",
        ],
        "성찰": [
            f"짧은데도 생각의 속도를 늦추게 해서, 지금 나를 다시 점검하게 만드는 문장이에요.",
            f"판단보다 질문을 남기는 결이 좋아서, 읽고 난 뒤에도 사유가 길게 이어져요.",
            f"'{core}'는 결론을 밀어붙이지 않아 오히려 더 깊게 오래 남는 문장이에요.",
        ],
    }
    candidates = templates.get(emotion_label) or templates.get("성찰", [])
    if not candidates:
        return _normalize_one_line(f"'{core}'는 감정과 주제를 균형 있게 건드려서 여운이 길게 남아요.")
    seed = int(hashlib.md5(f"{emotion_label}|{topic_label}|{core}".encode("utf-8")).hexdigest()[:8], 16)
    return _normalize_one_line(candidates[seed % len(candidates)])


def _sanitize_ai_comment_line(raw_text: str) -> str:
    if not raw_text:
        return ""
    emotion, topic, comment = _extract_labeled_fields(raw_text)
    if comment:
        raw_text = comment

    cleaned = _normalize_one_line(raw_text)
    cleaned = re.sub(r"^(감정|주제|코멘트)\s*[:=]\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = cleaned.strip(" \"'")
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


def _build_sentence_ai_analysis(
    sentence_text: str,
    thoughts: Optional[str],
    tags: List[str],
    book: Optional[Book],
) -> dict:
    normalized_sentence = _normalize_one_line(sentence_text)
    normalized_thoughts = _normalize_one_line(thoughts or "")
    normalized_tags = ",".join(sorted([tag.strip().lower() for tag in tags if tag.strip()]))
    key_seed = (
        f"{SENTENCE_AI_COMMENT_CACHE_VERSION}|"
        f"{normalized_sentence}|{normalized_thoughts}|{normalized_tags}|"
        f"{(book.title if book else '')}|{(book.theme if book else '')}|{(book.category if book else '')}"
    )
    cache_key = hashlib.md5(key_seed.encode("utf-8")).hexdigest()
    now = datetime.utcnow()

    cached = _sentence_ai_comment_cache.get(cache_key)
    if cached:
        expires_at, payload = cached
        if expires_at > now:
            return payload
        _sentence_ai_comment_cache.pop(cache_key, None)

    merged_text = " ".join(
        part for part in [normalized_sentence, normalized_thoughts, " ".join(tags[:5])] if part
    )
    emotion_label = _infer_sentence_emotion_label(merged_text)
    topic_label = _infer_sentence_topic_label(merged_text, book)

    fallback_comment = _build_fallback_sentence_comment(
        emotion_label=emotion_label,
        topic_label=topic_label,
        sentence_text=sentence_text,
    )

    prompt = (
        "문장 SNS 글을 읽고 자연스러운 한국어 한 줄 코멘트를 작성해줘.\n"
        "조건:\n"
        "- 한 줄, 문장 길이는 자연스럽게 작성(잘라내지 말 것)\n"
        "- 감정/주제 라벨(예: 감정=, 주제=) 사용 금지\n"
        "- 고정 문구나 교과서 톤 말고, 사람이 말하듯 자연스럽게\n"
        "- 문장을 그대로 반복 인용하지 말고 해석 중심으로 작성\n\n"
        f"문장: {normalized_sentence}\n"
        f"감상: {normalized_thoughts or '-'}\n"
        f"태그: {', '.join(tags[:5]) if tags else '-'}\n"
        f"도서: {(book.title if book else '-')}\n"
        f"도서 테마: {(book.theme if book else '-')}\n"
    )

    ai_raw = ""
    try:
        ai_result = AIFeatureService.chat_with_user(
            user_message=prompt,
            profile_summary="sentence-analysis",
            recent_dialogue="",
            context_note="",
        )
        ai_raw = _normalize_one_line(str(ai_result.get("reply") or ""))
    except Exception:
        ai_raw = ""

    parsed_emotion, parsed_topic, parsed_comment = _extract_labeled_fields(ai_raw)
    resolved_emotion = parsed_emotion or emotion_label
    resolved_topic = parsed_topic or topic_label

    ai_comment = _sanitize_ai_comment_line(parsed_comment or ai_raw)
    if len(ai_comment) < 10:
        ai_comment = fallback_comment
    resolved_comment = ai_comment

    payload = {
        "title": "AI Comment",
        "description": resolved_comment,
        "emotion_label": resolved_emotion,
        "topic_label": resolved_topic,
        "comment": resolved_comment,
    }
    _sentence_ai_comment_cache[cache_key] = (now + SENTENCE_AI_COMMENT_CACHE_TTL, payload)
    return payload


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

    item_payload = serialize_sentence_item(post, post.book, post.user, request)
    item_payload["ai_analysis"] = _build_sentence_ai_analysis(
        sentence_text=post.sentence_text or "",
        thoughts=post.thoughts,
        tags=parse_hashtags(post.hashtags),
        book=post.book,
    )

    return {
        "success": True,
        "data": {
            "item": item_payload,
            "related": [serialize_sentence_item(row, row.book, row.user, request) for row in related_rows],
            "is_mine": bool(current_user.id == post.user_id),
        },
    }


@router.post("/ai-comment")
def generate_sentence_ai_comment(
    payload: SentenceAICommentRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """문장 작성 중 감정/주제 분류 한 줄 AI 코멘트 생성"""
    book = None
    if payload.book_id:
        book = db.query(Book).filter(Book.id == payload.book_id).first()

    analysis = _build_sentence_ai_analysis(
        sentence_text=payload.sentence,
        thoughts=payload.thoughts,
        tags=normalize_hashtags(payload.tags),
        book=book,
    )

    return {
        "success": True,
        "data": analysis,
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
        if post.user_id != current_user.id:
            create_sentence_like_notification(
                db,
                user_id=post.user_id,
                sentence_id=post.id,
                actor_name=current_user.name or "사용자",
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
        if post.user_id != current_user.id:
            create_sentence_bookmark_notification(
                db,
                user_id=post.user_id,
                sentence_id=post.id,
                actor_name=current_user.name or "사용자",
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

    participant_rows = (
        db.query(SentenceComment.user_id)
        .filter(SentenceComment.post_id == sentence_id)
        .order_by(SentenceComment.created_at.desc(), SentenceComment.id.desc())
        .all()
    )
    participant_ids = []
    seen_participants = set()
    for row in participant_rows:
        participant_id = int(row[0])
        if participant_id in seen_participants:
            continue
        seen_participants.add(participant_id)
        participant_ids.append(participant_id)
        if len(participant_ids) >= 20:
            break

    comment = SentenceComment(
        post_id=sentence_id,
        user_id=current_user.id,
        content=payload.content.strip(),
    )
    db.add(comment)
    post.comment_count = (post.comment_count or 0) + 1

    if post.user_id != current_user.id:
        create_sentence_comment_notification(
            db,
            user_id=post.user_id,
            sentence_id=sentence_id,
            commenter_name=current_user.name or "사용자",
            comment_content=comment.content,
        )

    for participant_id in participant_ids:
        if participant_id in {current_user.id, post.user_id}:
            continue
        create_sentence_comment_reply_notification(
            db,
            user_id=participant_id,
            sentence_id=sentence_id,
            replier_name=current_user.name or "사용자",
            comment_content=comment.content,
        )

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
        create_follow_notification(
            db,
            user_id=user_id,
            follower_name=current_user.name or "사용자",
        )
    db.commit()

    followers_count = db.query(UserFollow).filter(UserFollow.following_id == user_id).count()
    following_count = db.query(UserFollow).filter(UserFollow.follower_id == user_id).count()
    return {
        "success": True,
        "data": {"following": following, "followers_count": followers_count, "following_count": following_count},
    }


@router.get("/users/{user_id}/follow-summary")
def get_follow_summary(
    user_id: int,
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    followers_count = db.query(UserFollow).filter(UserFollow.following_id == user_id).count()
    following_count = db.query(UserFollow).filter(UserFollow.follower_id == user_id).count()
    return {"success": True, "data": {"followers_count": followers_count, "following_count": following_count}}


def _build_follow_items(
    rows: list[tuple[UserFollow, User, Optional[str]]],
    request: Request,
    db: Session,
) -> list[dict]:
    if not rows:
        return []

    user_ids = [user.id for _, user, _ in rows]
    follower_count_rows = (
        db.query(UserFollow.following_id, func.count(UserFollow.id).label("cnt"))
        .filter(UserFollow.following_id.in_(user_ids))
        .group_by(UserFollow.following_id)
        .all()
    )
    follower_count_map = {int(row.following_id): int(row.cnt) for row in follower_count_rows}

    items: list[dict] = []
    for follow_row, user, avatar_url in rows:
        items.append(
            {
                "user_id": user.id,
                "name": f"@{(user.name or 'user').strip().replace(' ', '_').lower()}",
                "avatar": to_public_image_url(request, avatar_url),
                "followed_at": follow_row.created_at.isoformat() if follow_row.created_at else None,
                "follower_count": follower_count_map.get(user.id, 0),
            }
        )
    return items


@router.get("/users/{user_id}/following")
def get_user_following_list(
    user_id: int,
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    total = db.query(UserFollow).filter(UserFollow.follower_id == user_id).count()
    rows = (
        db.query(UserFollow, User, MyPageProfile.avatar_url)
        .join(User, User.id == UserFollow.following_id)
        .outerjoin(MyPageProfile, MyPageProfile.user_id == User.id)
        .filter(UserFollow.follower_id == user_id)
        .order_by(UserFollow.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    items = _build_follow_items(rows, request, db)
    return {"success": True, "data": {"items": items, "total": total}}


@router.get("/users/{user_id}/followers")
def get_user_follower_list(
    user_id: int,
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    total = db.query(UserFollow).filter(UserFollow.following_id == user_id).count()
    rows = (
        db.query(UserFollow, User, MyPageProfile.avatar_url)
        .join(User, User.id == UserFollow.follower_id)
        .outerjoin(MyPageProfile, MyPageProfile.user_id == User.id)
        .filter(UserFollow.following_id == user_id)
        .order_by(UserFollow.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    items = _build_follow_items(rows, request, db)
    return {"success": True, "data": {"items": items, "total": total}}


@router.get("/users/{user_id}/follow-status")
def get_follow_status(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    followers_count = db.query(UserFollow).filter(UserFollow.following_id == user_id).count()
    following_count = db.query(UserFollow).filter(UserFollow.follower_id == user_id).count()
    if current_user.id == user_id:
        return {
            "success": True,
            "data": {
                "following": False,
                "followers_count": followers_count,
                "following_count": following_count,
                "self": True,
            },
        }

    following = (
        db.query(UserFollow)
        .filter(UserFollow.follower_id == current_user.id, UserFollow.following_id == user_id)
        .first()
        is not None
    )
    return {
        "success": True,
        "data": {
            "following": following,
            "followers_count": followers_count,
            "following_count": following_count,
            "self": False,
        },
    }
