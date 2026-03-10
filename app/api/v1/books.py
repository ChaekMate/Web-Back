"""
도서 API 엔드포인트
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, load_only
from sqlalchemy import func, or_, desc, case
from typing import Any, Dict, List, Optional
from pydantic import BaseModel
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.auth import get_current_user_optional
from app.models.book import Book
from app.models.curator_pick_snapshot import CuratorPickSnapshot
from app.models.user import User
from app.services.book_service import BookService
from app.services.ai_feature_service import AIFeatureService
from app.services.book_ai_enrichment_service import BookAIEnrichmentService
from app.services.personalization_service import PersonalizationService
from app.services.personalization_consent_service import PersonalizationConsentService
from app.schemas.compare import BookCompareRequest
from datetime import datetime, timedelta, date
import re
import json
import random
import time
from urllib.parse import parse_qs, unquote, urlparse
from threading import Lock
from collections import defaultdict
from app.core.config import settings, curator_service
from app.models.category import Category

# AI curator 연동
import sys
from pathlib import Path

# AI curator 경로 설정 및 import
CURATOR_AI_AVAILABLE = False
try:
    # AI/curator 경로
    backend_root = Path(__file__).resolve().parent.parent.parent.parent
    ai_curator_path = backend_root.parent / "AI" / "curator"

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
UNKNOWN_AUTHOR = "저자 미상"
CURATOR_PICK_CACHE_HOURS = 1
CURATOR_PICK_MIN_CANDIDATE_SIZE = 48
PUBLIC_LIST_CACHE_TTL_SECONDS = 120
PUBLIC_SEARCH_CACHE_TTL_SECONDS = 60

BOOK_SUMMARY_LOAD_ONLY = (
    Book.id,
    Book.title,
    Book.author,
    Book.publisher,
    Book.isbn,
    Book.cover_image,
    Book.price,
    Book.rating,
    Book.theme,
    Book.category,
    Book.category_id,
    Book.published_date,
    Book.source_name,
    Book.click_count,
    Book.review_count,
    Book.updated_at,
)

_PUBLIC_RESPONSE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_PUBLIC_RESPONSE_CACHE_LOCK = Lock()

# 카테고리 텍스트(books.category) 보정용 동의어 매핑
CATEGORY_TEXT_ALIASES = {
    "소설": ["novel", "fiction", "문학"],
    "문학": ["novel", "fiction", "소설", "essay"],
    "에세이": ["essay"],
    "자기계발": ["self-improvement", "motivation", "success"],
    "경제": ["economics", "business", "finance", "경영", "재테크"],
    "경영": ["business", "management", "economics", "경제"],
    "인문": ["humanities", "philosophy", "history"],
    "철학": ["philosophy", "humanities", "인문"],
    "역사": ["history", "humanities", "인문"],
    "사회": ["social", "sociology", "humanities", "사회과학"],
    "사회과학": ["social", "sociology", "humanities", "사회"],
    "과학": ["science", "scientific", "기술", "it"],
    "기술": ["technology", "science", "it", "컴퓨터"],
    "컴퓨터": ["computer", "it", "programming", "기술"],
    "아동": ["children", "kid", "young"],
    "어린이": ["children", "kid", "young", "아동"],
    "만화": ["comic", "webtoon", "graphic novel"],
    "예술": ["art", "culture", "design"],
}

ALL_BOOK_CATEGORY_KEYWORDS = {
    "novel": ["소설", "문학", "fiction", "novel", "시", "희곡", "아동", "어린이"],
    "humanities": ["인문", "철학", "역사", "사회", "humanities", "history", "philosophy"],
    "economics": ["경제", "경영", "자기계발", "business", "economics", "management"],
    "science": ["과학", "기술", "공학", "science", "technology", "it", "ai", "컴퓨터"],
    "art": ["예술", "디자인", "음악", "미술", "art", "design", "culture"],
    "essay": ["에세이", "수필", "essay", "healing", "감성"],
}

CATEGORY_TOKEN_BOUNDARY_REGEX = r"[\s,/>|^·ㆍ;&()\[\]{}:+]"


def _build_public_cache_key(name: str, **params: Any) -> str:
    return f"{name}:{json.dumps(params, ensure_ascii=False, sort_keys=True, default=str)}"


def _get_public_cached_response(cache_key: str) -> Optional[dict[str, Any]]:
    now = time.time()
    with _PUBLIC_RESPONSE_CACHE_LOCK:
        cached = _PUBLIC_RESPONSE_CACHE.get(cache_key)
        if not cached:
            return None
        expires_at, payload = cached
        if expires_at <= now:
            _PUBLIC_RESPONSE_CACHE.pop(cache_key, None)
            return None
        return payload


def _set_public_cached_response(cache_key: str, payload: dict[str, Any], ttl_seconds: int) -> dict[str, Any]:
    with _PUBLIC_RESPONSE_CACHE_LOCK:
        _PUBLIC_RESPONSE_CACHE[cache_key] = (time.time() + ttl_seconds, payload)
    return payload


def _invalidate_public_cache(*prefixes: str) -> None:
    if not prefixes:
        return
    with _PUBLIC_RESPONSE_CACHE_LOCK:
        target_keys = [
            cache_key
            for cache_key in _PUBLIC_RESPONSE_CACHE.keys()
            if any(cache_key.startswith(prefix) for prefix in prefixes)
        ]
        for cache_key in target_keys:
            _PUBLIC_RESPONSE_CACHE.pop(cache_key, None)


def _build_curator_cache_key(limit: int) -> str:
    return f"curator_picks:limit:{limit}"


def _serialize_curator_book(book: Book) -> dict:
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else UNKNOWN_AUTHOR,
        "publisher": (book.publisher or "").replace("^", ", "),
        "price": book.price,
        "cover_image": _normalize_cover_image_url(book.cover_image),
        "theme": book.theme,
        "category": book.category,
        "description": book.description,
    }


def _load_curator_candidate_books(db: Session, limit: int) -> List[Book]:
    candidate_limit = max(CURATOR_PICK_MIN_CANDIDATE_SIZE, limit * 16)
    candidates = (
        db.query(Book)
        .filter(Book.title.isnot(None))
        .order_by(
            desc(Book.is_popular),
            desc(Book.rating),
            desc(Book.review_count),
            desc(Book.click_count),
            desc(Book.id),
        )
        .limit(candidate_limit)
        .all()
    )

    # 데이터가 적은 환경에서는 랜덤 보강으로 후보 다양성 유지
    if len(candidates) < candidate_limit:
        shortfall = candidate_limit - len(candidates)
        existing_ids = {book.id for book in candidates}
        random_query = db.query(Book).filter(Book.title.isnot(None))
        if existing_ids:
            random_query = random_query.filter(~Book.id.in_(existing_ids))
        random_books = random_query.order_by(func.random()).limit(shortfall).all()
        candidates.extend(random_books)

    unique: Dict[int, Book] = {}
    for book in candidates:
        unique.setdefault(book.id, book)
    return list(unique.values())


def _generate_curator_pick_payload(db: Session, limit: int) -> Dict[str, Any]:
    candidates = _load_curator_candidate_books(db=db, limit=limit)
    if not candidates:
        return {
            "data": [],
            "selection_ai_provider": "fallback",
            "selection_ai_model": "rule-based",
        }

    selection_message = (
        "추천 페이지 서포터즈 추천 도서를 선정해줘. "
        "다양한 독서 취향을 고려해 테마 편향 없이 균형 있게 고르고, "
        "대중성·완성도·화제성을 함께 반영해줘."
    )
    selection_result = AIFeatureService.recommend_books(
        message=selection_message,
        profile_summary="공용 추천 슬롯(개인 맞춤 아님)",
        candidate_books=candidates,
        top_k=limit,
    )
    selected_books = list(selection_result.get("books") or [])
    reason_map = dict(selection_result.get("reasons") or {})

    if len(selected_books) < limit:
        used_ids = {book.id for book in selected_books}
        for book in candidates:
            if book.id in used_ids:
                continue
            selected_books.append(book)
            used_ids.add(book.id)
            if len(selected_books) >= limit:
                break

    selected_books = selected_books[:limit]
    books_data = [_serialize_curator_book(book) for book in selected_books]

    curator_recommendations = AIFeatureService.generate_curator_comments(books_data)
    if len(curator_recommendations) != len(books_data):
        curator_recommendations = curator_service.generate_comments_for_books(books_data)

    if len(curator_recommendations) != len(books_data):
        raise ValueError("curator recommendation size mismatch")

    available_curators = [dict(curator) for curator in AIFeatureService.CURATORS]
    used_curator_names: set[str] = set()
    used_curator_specialties: set[str] = set()
    normalized_curator_recommendations: List[dict] = []
    for book_data, curator_rec in zip(books_data, curator_recommendations):
        normalized = dict(curator_rec)
        current_name = str(normalized.get("curator_name") or "").strip()
        current_specialty = str(normalized.get("curator_specialty") or "").strip()
        is_unique = (
            current_name
            and current_specialty
            and current_name not in used_curator_names
            and current_specialty not in used_curator_specialties
        )

        if not is_unique:
            themed_candidates = [
                curator for curator in available_curators
                if curator["name"] not in used_curator_names
                and curator["specialty"] not in used_curator_specialties
                and book_data.get("theme") in curator.get("themes", [])
            ]
            fallback_candidates = [
                curator for curator in available_curators
                if curator["name"] not in used_curator_names
                and curator["specialty"] not in used_curator_specialties
            ]
            selected_curator = (themed_candidates or fallback_candidates or available_curators)[0]
            normalized["curator_name"] = selected_curator["name"]
            normalized["curator_specialty"] = selected_curator["specialty"]
            normalized["curator_avatar"] = selected_curator["avatar"]

        used_curator_names.add(str(normalized.get("curator_name") or ""))
        used_curator_specialties.add(str(normalized.get("curator_specialty") or ""))
        normalized_curator_recommendations.append(normalized)

    response_data: List[dict] = []
    for book_data, curator_rec in zip(books_data, normalized_curator_recommendations):
        combined_data = {
            **book_data,
            "curator_name": curator_rec["curator_name"],
            "curator_specialty": curator_rec["curator_specialty"],
            "curator_avatar": curator_rec["curator_avatar"],
            "curator_comment": curator_rec["comment"],
            "selection_reason": reason_map.get(book_data["id"], ""),
        }
        response_data.append(combined_data)

    return {
        "data": response_data,
        "selection_ai_provider": selection_result.get("provider", "fallback"),
        "selection_ai_model": selection_result.get("model", "rule-based"),
    }


def serialize_book_summary(book: Book) -> dict:
    """Book 모델을 요약 형태로 변환 (목록용)"""
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else UNKNOWN_AUTHOR,
        "publisher": book.publisher.replace("^", ", ") if book.publisher else "",
        "isbn": book.isbn,
        "cover_image": _normalize_cover_image_url(book.cover_image),
        "price": book.price,
        "rating": book.rating,
        "theme": book.theme,
        "category": book.category,
        "published_date": str(book.published_date) if book.published_date else None,
        "source_name": book.source_name,
    }


def _build_purchase_links(book: Book) -> dict:
    return {
        "coupang": book.coupang_link,
        "aladin": book.aladin_link,
        "yes24": book.yes24_link,
        "kyobo": book.kyobo_link,
    }


def _parse_toc_lines(raw_toc: Optional[str]) -> list[str]:
    if not raw_toc:
        return []
    lines = []
    for item in raw_toc.splitlines():
        cleaned = item.strip().lstrip("-").strip()
        if cleaned:
            lines.append(cleaned)
    return lines


def _description_looks_truncated(description: Optional[str]) -> bool:
    text = str(description or "").strip()
    if not text:
        return True
    if text.endswith(("...", "..", "…", "⋯")):
        return True
    if re.search(r"[,:;·ㆍ(\\[\\{\"'“‘-]$", text):
        return True
    if len(text) < 120:
        return True
    if len(text) < 420 and not re.search(r"[.!?。！？…]$|다\\.$|요\\.$|니다\\.$", text):
        return True
    return False


def _normalize_cover_image_url(cover_image: Optional[str]) -> str:
    raw = str(cover_image or "").strip()
    if not raw:
        return DEFAULT_IMAGE

    if "search1.kakaocdn.net/thumb/" in raw and "fname=" in raw:
        try:
            parsed = urlparse(raw)
            encoded_fname = parse_qs(parsed.query).get("fname", [""])[0]
            decoded = unquote(encoded_fname).strip()
            if decoded:
                if decoded.startswith("http://"):
                    decoded = "https://" + decoded[len("http://"):]
                return decoded
        except Exception:
            pass

    if raw.startswith("http://"):
        raw = "https://" + raw[len("http://"):]

    return raw


def serialize_book(book: Book) -> dict:
    """Book 모델을 전체 형태로 변환 (상세 페이지용)"""
    insight_payload = BookAIEnrichmentService.build_insight_payload(book)
    description_summary = str(insight_payload.get("description_summary") or "").strip()
    description_is_generated = False
    if _description_looks_truncated(book.description):
        description = description_summary or BookAIEnrichmentService._fallback_description(book)
        description_is_generated = True
    else:
        description = book.description

    return {
        "id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else UNKNOWN_AUTHOR,
        "publisher": book.publisher.replace("^", ", ") if book.publisher else "",
        "isbn": book.isbn,
        "cover_image": _normalize_cover_image_url(book.cover_image),
        "description": description,
        "description_is_ai": description_is_generated,
        "overview": insight_payload.get("overview"),
        "recommendation_comment": insight_payload.get("recommendation_comment"),
        "recommendation_comment_is_generated": True,
        "price": book.price,
        "rating": book.rating,
        "theme": book.theme,
        "published_date": str(book.published_date) if book.published_date else None,
        "page_count": book.page_count,
        "purchase_links": _build_purchase_links(book),
        "source_name": book.source_name,
    }


def build_search_filter(query_text: str, search_type: str = "all"):
    """검색 타입에 맞는 WHERE 조건 생성"""
    query_lower = query_text.lower().strip()
    search_type = (search_type or "all").lower()

    if search_type == "book":
        return or_(
            Book.title.ilike(f"%{query_lower}%"),
            Book.description.ilike(f"%{query_lower}%"),
        )
    if search_type == "author":
        return Book.author.ilike(f"%{query_lower}%")
    if search_type == "publisher":
        return Book.publisher.ilike(f"%{query_lower}%")

    return or_(
        Book.title.ilike(f"%{query_lower}%"),
        Book.author.ilike(f"%{query_lower}%"),
        Book.publisher.ilike(f"%{query_lower}%"),
        Book.description.ilike(f"%{query_lower}%"),
    )


def extract_sentence_quote(description: Optional[str], title: Optional[str]) -> str:
    """설명 텍스트에서 문장 SNS용 짧은 문장 추출"""
    if description:
        cleaned = re.sub(r"\s+", " ", description).strip()
        candidates = re.split(r"(?<=[\.\!\?。！？])\s+", cleaned)
        for candidate in candidates:
            sentence = candidate.strip().strip('"').strip("'")
            if len(sentence) >= 18:
                return sentence[:140] + ("..." if len(sentence) > 140 else "")
        if cleaned:
            return cleaned[:140] + ("..." if len(cleaned) > 140 else "")
    return f"{title or '도서'}에서 찾은 인상 깊은 문장"


def build_sentence_author_handle(author: Optional[str]) -> str:
    base = (author or "reader").split(",")[0].strip()
    base = re.sub(r"\s+", "_", base)
    base = re.sub(r"[^0-9a-zA-Z가-힣_]", "", base)
    return f"@{base.lower() or 'reader'}"


def to_relative_date_text(published_date: Optional[date], fallback_days: int = 0) -> str:
    if not published_date:
        return f"{fallback_days + 1}일 전"
    now = datetime.now().date()
    days = max(0, (now - published_date).days)
    if days == 0:
        return "오늘"
    if days < 30:
        return f"{days}일 전"
    months = days // 30
    if months < 12:
        return f"{months}개월 전"
    years = months // 12
    return f"{years}년 전"


@router.get("/sentence-feed")
def get_sentence_feed(
    sort: str = Query("latest", pattern="^(latest|popular|saved)$", description="정렬 (latest/popular/saved)"),
    tag: Optional[str] = Query(None, description="태그 필터"),
    limit: int = Query(12, ge=1, le=50, description="조회 개수"),
    offset: int = Query(0, ge=0, description="오프셋"),
    db: Session = Depends(get_db),
):
    """문장 SNS 피드 데이터 (도서 실데이터 기반)"""
    query = db.query(Book).filter(Book.description.isnot(None)).filter(func.length(Book.description) > 0)

    tag_value = (tag or "").strip().lstrip("#")
    if tag_value:
        like_tag = f"%{tag_value.lower()}%"
        query = query.filter(
            or_(
                func.lower(Book.theme).like(like_tag),
                func.lower(Book.category).like(like_tag),
                func.lower(Book.keywords).like(like_tag),
                func.lower(Book.title).like(like_tag),
                func.lower(Book.author).like(like_tag),
                func.lower(Book.description).like(like_tag),
            )
        )

    if sort == "latest":
        query = query.order_by(Book.updated_at.desc(), Book.id.desc())
    elif sort == "popular":
        query = query.order_by((Book.click_count + Book.review_count).desc(), Book.rating.desc(), Book.id.desc())
    else:
        query = query.order_by(Book.review_count.desc(), Book.click_count.desc(), Book.id.desc())

    total = query.count()
    books = query.offset(offset).limit(limit).all()

    items = []
    tag_counter = {}
    for index, book in enumerate(books):
        quote = extract_sentence_quote(book.description, book.title)
        likes = int((book.review_count or 0) + (book.click_count or 0) // 5)
        comments = int((book.review_count or 0) * 0.35 + (book.purchase_count or 0))
        bookmarks = int((book.click_count or 0) // 4 + (book.review_count or 0))
        theme_label = (book.theme or "").strip() or "에세이"

        hashtag = f"#{theme_label}"
        tag_counter[hashtag] = tag_counter.get(hashtag, 0) + 1

        items.append(
            {
                "id": book.id,
                "quote": quote,
                "date_text": to_relative_date_text(book.published_date, index),
                "book": {
                    "id": book.id,
                    "title": book.title,
                    "author": book.author.replace("^", ", ") if book.author else UNKNOWN_AUTHOR,
                    "cover_image": book.cover_image or DEFAULT_IMAGE,
                },
                "author": {
                    "name": build_sentence_author_handle(book.author),
                    "avatar": "/src/images/default-profile.svg",
                },
                "stats": {
                    "likes": likes,
                    "comments": comments,
                    "bookmarks": bookmarks,
                },
                "tags": [hashtag],
            }
        )

    trending_tags = [tag_name for tag_name, _ in sorted(tag_counter.items(), key=lambda x: x[1], reverse=True)[:8]]

    feature = items[0] if items else None

    return {
        "success": True,
        "data": {
            "feature": feature,
            "items": items,
            "trending_tags": trending_tags,
            "total": total,
            "sort": sort,
            "tag": f"#{tag_value}" if tag_value else None,
        },
    }


def get_search_type_counts(db: Session, query_text: str) -> dict:
    """검색어 기준 타입별 결과 개수"""
    counts = (
        db.query(
            func.count(case((build_search_filter(query_text, "all"), 1))).label("all_count"),
            func.count(case((build_search_filter(query_text, "book"), 1))).label("book_count"),
            func.count(case((build_search_filter(query_text, "author"), 1))).label("author_count"),
            func.count(case((build_search_filter(query_text, "publisher"), 1))).label("publisher_count"),
        )
        .one()
    )
    return {
        "all": int(counts.all_count or 0),
        "book": int(counts.book_count or 0),
        "author": int(counts.author_count or 0),
        "publisher": int(counts.publisher_count or 0),
    }


def _normalize_category_keyword(value: Optional[str]) -> str:
    normalized = re.sub(r"\s+", " ", str(value or "").strip().lower())
    return normalized.strip()


def _extract_category_tokens(value: Optional[str]) -> list[str]:
    normalized = _normalize_category_keyword(value)
    if not normalized:
        return []

    cleaned = re.sub(r"\([^)]*\)", " ", normalized)
    cleaned = re.sub(CATEGORY_TOKEN_BOUNDARY_REGEX, "|", cleaned)
    parts = [part.strip() for part in cleaned.split("|") if part.strip()]

    tokens = {normalized}
    for part in parts:
        tokens.add(part)
        compact = part.replace(" ", "")
        if compact:
            tokens.add(compact)

    compact_full = normalized.replace(" ", "")
    if compact_full:
        tokens.add(compact_full)

    return [token for token in tokens if token]


def expand_category_keywords(category_names: List[str]) -> List[str]:
    """카테고리명 + 동의어 확장 (정확 매칭용)"""
    keywords = set()
    for name in category_names:
        if not name:
            continue
        for token in _extract_category_tokens(name):
            keywords.add(token)
        for alias in CATEGORY_TEXT_ALIASES.get(name.strip(), []):
            for token in _extract_category_tokens(alias):
                keywords.add(token)
    return list(keywords)


def build_category_match_filter(category_ids: List[int], category_names: List[str]):
    """
    카테고리 매칭 필터:
    1) books.category_id (정규화된 FK)
    2) books.category 텍스트 (레거시/미정규화 데이터)
    """
    conditions = []

    if category_ids:
        conditions.append(Book.category_id.in_(category_ids))

    for keyword in expand_category_keywords(category_names):
        conditions.append(
            Book.category.op("~*")(
                rf"(^|{CATEGORY_TOKEN_BOUNDARY_REGEX}){re.escape(keyword)}($|{CATEGORY_TOKEN_BOUNDARY_REGEX})"
            )
        )

    if not conditions:
        return None

    return or_(*conditions)


@router.get("/all")
def get_all_books(
    q: Optional[str] = Query(None, description="검색 키워드"),
    category: str = Query("all", description="카테고리 키 (all|novel|humanities|economics|science|art|essay)"),
    sort: str = Query("recent", pattern="^(recent|rating|price-low|price-high)$"),
    page: int = Query(1, ge=1, description="페이지 번호"),
    limit: int = Query(20, ge=1, le=100, description="페이지당 도서 개수"),
    db: Session = Depends(get_db),
):
    """전체 도서 목록 조회 (페이징/필터/정렬 지원)"""
    cache_key = _build_public_cache_key(
        "all_books",
        q=q or "",
        category=category,
        sort=sort,
        page=page,
        limit=limit,
    )
    cached = _get_public_cached_response(cache_key)
    if cached is not None:
        return cached

    query = db.query(Book).options(load_only(*BOOK_SUMMARY_LOAD_ONLY))

    keyword = (q or "").strip()
    if keyword:
        query = query.filter(build_search_filter(keyword, "all"))

    normalized_category = (category or "all").strip().lower()
    if normalized_category != "all":
        category_keywords = ALL_BOOK_CATEGORY_KEYWORDS.get(normalized_category, [])
        if category_keywords:
            category_conditions = []
            for token in category_keywords:
                like_pattern = f"%{token.lower()}%"
                category_conditions.append(func.lower(func.coalesce(Book.category, "")).like(like_pattern))
                category_conditions.append(func.lower(func.coalesce(Book.theme, "")).like(like_pattern))
                category_conditions.append(func.lower(func.coalesce(Book.title, "")).like(like_pattern))
            query = query.filter(or_(*category_conditions))

    total = query.order_by(None).count()
    total_pages = (total + limit - 1) // limit if total else 0

    if sort == "recent":
        query = query.order_by(Book.updated_at.desc(), Book.id.desc())
    elif sort == "rating":
        query = query.order_by(Book.rating.desc(), Book.id.desc())
    elif sort == "price-low":
        query = query.order_by(Book.price.asc().nullslast(), Book.id.desc())
    else:
        query = query.order_by(Book.price.desc().nullslast(), Book.id.desc())

    offset = (page - 1) * limit
    books = query.offset(offset).limit(limit).all()

    return _set_public_cached_response(cache_key, {
        "success": True,
        "data": [serialize_book_summary(book) for book in books],
        "pagination": {
            "total": total,
            "page": page,
            "limit": limit,
            "total_pages": total_pages,
        },
        "filters": {
            "q": keyword or None,
            "category": normalized_category,
            "sort": sort,
        },
    }, PUBLIC_LIST_CACHE_TTL_SECONDS)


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
    cache_key = _build_public_cache_key(
        "popular_books",
        limit=limit,
        period=period or "",
        theme=theme or "",
    )
    cached = _get_public_cached_response(cache_key)
    if cached is not None:
        return cached

    # 기본 쿼리
    query = db.query(Book).options(load_only(*BOOK_SUMMARY_LOAD_ONLY))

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
    query = query.order_by(
        Book.click_count.desc(),
        Book.rating.desc(),
        Book.review_count.desc(),
        Book.id.desc(),
    )

    books = query.limit(limit).all()

    print(f"📊 필터 후 도서 개수: {len(books)}")

    books_with_ranking = []
    for index, book in enumerate(books, start=1):
        book_data = serialize_book_summary(book)
        book_data["ranking"] = index

        if index == 1:
            book_data["ranking_change"] = random.choice([0, 1, 2, 3])
        elif index <= 3:
            book_data["ranking_change"] = random.choice([-1, 0, 1, 2])
        elif index == limit:
            book_data["ranking_change"] = random.choice([-2, -1, 0])
        else:
            book_data["ranking_change"] = random.choice([-1, 0, 1, None])

        books_with_ranking.append(book_data)

    return _set_public_cached_response(cache_key, {
        "success": True,
        "data": books_with_ranking,
        "filters": {"period": period, "theme": theme},
    }, 15)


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

    cache_key = _build_public_cache_key(
        "theme_books",
        theme=theme,
        sort=sort,
        page=page,
        limit=limit,
    )
    cached = _get_public_cached_response(cache_key)
    if cached is not None:
        return cached

    # 기본 쿼리
    query = db.query(Book).options(load_only(*BOOK_SUMMARY_LOAD_ONLY)).filter(Book.theme == theme)

    total = query.order_by(None).count()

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

    # 페이지네이션
    offset = (page - 1) * limit
    books = query.offset(offset).limit(limit).all()

    return _set_public_cached_response(cache_key, {
        "success": True,
        "data": [serialize_book_summary(book) for book in books],
        "pagination": {
            "total": total,
            "page": page,
            "limit": limit,
            "total_pages": (total + limit - 1) // limit if total > 0 else 0,
        },
        "filters": {"theme": theme, "sort": sort},
    }, PUBLIC_LIST_CACHE_TTL_SECONDS)


@router.get("/curator-picks")
async def get_curator_picks(
    limit: int = Query(3, ge=1, le=10),
    refresh: bool = Query(default=False, description="true면 캐시를 무시하고 AI 추천을 재생성합니다."),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """큐레이터 추천 도서 (6시간 캐시 + AI 도서 선택 + AI 멘트)"""
    try:
        del current_user
        cache_key = _build_curator_cache_key(limit)
        now = datetime.utcnow()

        snapshot = (
            db.query(CuratorPickSnapshot)
            .filter(CuratorPickSnapshot.cache_key == cache_key)
            .first()
        )

        snapshot_is_fresh = bool(snapshot and snapshot.expires_at and snapshot.expires_at > now)
        if snapshot and not refresh and snapshot_is_fresh:
            try:
                cached_data = json.loads(snapshot.payload_json or "[]")
                if isinstance(cached_data, list):
                    return {
                        "success": True,
                        "cached": True,
                        "cache_fresh": True,
                        "refreshed_at": snapshot.generated_at.isoformat() if snapshot.generated_at else None,
                        "cache_expires_at": snapshot.expires_at.isoformat() if snapshot.expires_at else None,
                        "selection_ai_provider": snapshot.ai_provider,
                        "selection_ai_model": snapshot.ai_model,
                        "data": cached_data,
                    }
            except json.JSONDecodeError:
                pass

        generated = _generate_curator_pick_payload(db=db, limit=limit)
        payload_data = generated.get("data", [])
        ai_provider = generated.get("selection_ai_provider")
        ai_model = generated.get("selection_ai_model")
        expires_at = now + timedelta(hours=CURATOR_PICK_CACHE_HOURS)

        if snapshot is None:
            snapshot = CuratorPickSnapshot(
                cache_key=cache_key,
                limit=limit,
                payload_json=json.dumps(payload_data, ensure_ascii=False),
                ai_provider=ai_provider,
                ai_model=ai_model,
                generated_at=now,
                expires_at=expires_at,
            )
            db.add(snapshot)
        else:
            snapshot.limit = limit
            snapshot.payload_json = json.dumps(payload_data, ensure_ascii=False)
            snapshot.ai_provider = ai_provider
            snapshot.ai_model = ai_model
            snapshot.generated_at = now
            snapshot.expires_at = expires_at

        db.commit()

        return {
            "success": True,
            "cached": False,
            "refreshed_at": now.isoformat(),
            "cache_expires_at": expires_at.isoformat(),
            "selection_ai_provider": ai_provider,
            "selection_ai_model": ai_model,
            "data": payload_data,
        }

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
    cache_key = _build_public_cache_key("new_books", limit=limit, offset=offset)
    cached = _get_public_cached_response(cache_key)
    if cached is not None:
        return cached

    # 출간일 기준 최신순 정렬
    books = (
        db.query(Book)
        .options(load_only(*BOOK_SUMMARY_LOAD_ONLY))
        .order_by(Book.published_date.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )

    # 전체 개수
    total = db.query(Book).count()

    return _set_public_cached_response(cache_key, {
        "success": True,
        "total": total,
        "data": [serialize_book_summary(book) for book in books],
    }, PUBLIC_LIST_CACHE_TTL_SECONDS)


@router.get("/new-books")
def get_new_books_compat(
    sort: str = Query(
        "recent", pattern="^(recent|popular|review|price-low|price-high)$"
    ),
    page: int = Query(default=1, ge=1, description="페이지 번호"),
    limit: int = Query(default=9, ge=1, le=100, description="페이지당 도서 개수"),
    period: Optional[str] = Query(
        None, description="기간 필터 (week, month, three-months)"
    ),
    category: Optional[str] = Query(None, description="카테고리 필터"),
    q: Optional[str] = Query(None, description="카테고리 내 검색어"),
    db: Session = Depends(get_db),
):
    """
    신간 페이지 호환 엔드포인트
    프론트(new-books.ts)에서 사용 중인 쿼리 포맷을 지원한다.
    """
    cache_key = _build_public_cache_key(
        "new_books_compat",
        sort=sort,
        page=page,
        limit=limit,
        period=period or "",
        category=category or "",
        q=q or "",
    )
    cached = _get_public_cached_response(cache_key)
    if cached is not None:
        return cached

    query = db.query(Book).options(load_only(*BOOK_SUMMARY_LOAD_ONLY))

    if period:
        today = datetime.now().date()
        if period == "week":
            start_date = today - timedelta(days=7)
            query = query.filter(Book.published_date >= start_date)
        elif period == "month":
            start_date = today - timedelta(days=30)
            query = query.filter(Book.published_date >= start_date)
        elif period == "three-months":
            start_date = today - timedelta(days=90)
            query = query.filter(Book.published_date >= start_date)

    if category and category != "all":
        query = query.filter(
            or_(
                Book.theme == category,
                Book.category.ilike(f"%{category}%"),
            )
        )

    if q:
        keyword = q.strip()
        if keyword:
            query = query.filter(build_search_filter(keyword, "all"))

    total = query.order_by(None).count()
    total_pages = (total + limit - 1) // limit if total else 0

    if sort == "recent":
        query = query.order_by(Book.published_date.desc())
    elif sort == "popular":
        query = query.order_by(Book.click_count.desc(), Book.rating.desc())
    elif sort == "review":
        query = query.order_by(Book.rating.desc())
    elif sort == "price-low":
        query = query.order_by(Book.price.asc())
    elif sort == "price-high":
        query = query.order_by(Book.price.desc())

    offset = (page - 1) * limit
    books = query.offset(offset).limit(limit).all()

    return _set_public_cached_response(cache_key, {
        "success": True,
        "data": [serialize_book_summary(book) for book in books],
        "pagination": {
            "total": total,
            "page": page,
            "limit": limit,
            "total_pages": total_pages,
        },
    }, PUBLIC_LIST_CACHE_TTL_SECONDS)

@router.get("/categories")
async def get_categories_with_counts(
    q: Optional[str] = Query(
        None, description="검색어 (검색 결과별 카테고리 개수 필터링용)"
    ),
    search_type: str = Query(
        "all",
        pattern="^(all|book|author|publisher)$",
        description="검색 타입 (all, book, author, publisher)",
    ),
    db: Session = Depends(get_db),
):
    """
    카테고리 목록 조회 (계층 구조 + 검색 결과 개수)

    - 대분류와 세부 카테고리를 계층 구조로 반환
    - 검색어가 있으면 해당 검색어에 대한 카테고리별 도서 개수 포함
    - 검색어가 없으면 전체 도서 개수 반환
    """
    try:
        cache_key = _build_public_cache_key(
            "category_counts",
            q=q or "",
            search_type=search_type,
        )
        cached = _get_public_cached_response(cache_key)
        if cached is not None:
            return cached

        categories = (
            db.query(Category)
            .order_by(Category.parent_id.asc().nullsfirst(), Category.display_order.asc(), Category.id.asc())
            .all()
        )
        parent_categories = [category for category in categories if category.parent_id is None]
        subcategories_by_parent: dict[int, list[Category]] = defaultdict(list)
        category_keyword_map: dict[str, set[int]] = defaultdict(set)

        for category in categories:
            if category.parent_id is not None:
                subcategories_by_parent[int(category.parent_id)].append(category)
            for keyword in expand_category_keywords([category.name]):
                category_keyword_map[keyword].add(category.id)

        book_query = db.query(Book.id, Book.category_id, Book.category)
        if q:
            book_query = book_query.filter(build_search_filter(q, search_type))
        book_rows = book_query.all()

        matched_book_ids_by_category: dict[int, set[int]] = {
            category.id: set() for category in categories
        }

        for book_id, category_fk, category_text in book_rows:
            if category_fk in matched_book_ids_by_category:
                matched_book_ids_by_category[int(category_fk)].add(int(book_id))

            for token in _extract_category_tokens(category_text):
                for category_id in category_keyword_map.get(token, set()):
                    matched_book_ids_by_category[category_id].add(int(book_id))

        result = []
        total_count = len(book_rows)

        for parent in parent_categories:
            parent_matches = set(matched_book_ids_by_category.get(parent.id, set()))
            subcategories_payload = []

            for sub in subcategories_by_parent.get(parent.id, []):
                sub_matches = matched_book_ids_by_category.get(sub.id, set())
                parent_matches.update(sub_matches)
                subcategories_payload.append(
                    {"id": sub.id, "name": sub.name, "count": len(sub_matches)}
                )

            result.append(
                {
                    "id": parent.id,
                    "name": parent.name,
                    "count": len(parent_matches),
                    "subcategories": subcategories_payload,
                }
            )

        print(
            f"📂 카테고리 조회 완료: 대분류 {len(result)}개, 전체 도서 {total_count}건"
        )

        if q:
            search_type_counts = get_search_type_counts(db, q)
        else:
            total_books = db.query(func.count(Book.id)).scalar() or 0
            search_type_counts = {
                "all": total_books,
                "book": total_books,
                "author": total_books,
                "publisher": total_books,
            }

        return _set_public_cached_response(cache_key, {
            "success": True,
            "data": result,
            "total": total_count,
            "search_type_counts": search_type_counts,
        }, PUBLIC_LIST_CACHE_TTL_SECONDS)

    except Exception as e:
        print(f"❌ 카테고리 조회 실패: {e}")
        import traceback

        traceback.print_exc()
        raise HTTPException(status_code=500, detail="카테고리 조회 실패")

@router.get("/search")
def search_books(
    q: str = Query(..., description="검색 키워드"),
    category_id: Optional[List[int]] = Query(None, description="카테고리 ID (복수 선택 가능)"),
    search_type: str = Query(
        "all",
        pattern="^(all|book|author|publisher)$",
        description="검색 타입 (all, book, author, publisher)",
    ),
    limit: int = Query(default=20, ge=1, le=100, description="조회할 도서 개수"),
    offset: int = Query(default=0, ge=0, description="건너뛸 개수"),
    db: Session = Depends(get_db),
):
    """
    도서 검색 (카테고리 필터 포함 + 가중치 기반 정확도 정렬)
    
    - **q**: 검색 키워드 (제목, 저자, 출판사, 설명에서 검색)
    - **category_id**: 카테고리 필터 (복수 선택 가능)
    """
    try:
        normalized_category_ids = sorted(set(category_id or []))
        cache_key = _build_public_cache_key(
            "search_books",
            q=q,
            category_id=normalized_category_ids,
            search_type=search_type,
            limit=limit,
            offset=offset,
        )
        cached = _get_public_cached_response(cache_key)
        if cached is not None:
            return cached

        query_lower = q.lower().strip()
        keywords = query_lower.split()
        
        # 기본 검색 쿼리
        base_query = (
            db.query(Book)
            .options(
                load_only(
                    Book.id,
                    Book.title,
                    Book.author,
                    Book.publisher,
                    Book.isbn,
                    Book.cover_image,
                    Book.price,
                    Book.rating,
                    Book.theme,
                    Book.category,
                    Book.category_id,
                )
            )
            .filter(build_search_filter(q, search_type))
        )

        # 카테고리 필터 적용
        if category_id:
            selected_category_ids = set()
            selected_category_names = set()
            categories = db.query(Category).filter(Category.id.in_(category_id)).all()

            found_ids = {c.id for c in categories}
            missing_ids = sorted(list(set(category_id) - found_ids))
            if missing_ids:
                raise HTTPException(
                    status_code=404,
                    detail=f"카테고리를 찾을 수 없습니다: {missing_ids}",
                )

            for category in categories:
                selected_category_names.add(category.name)
                if category.parent_id is None:
                    selected_category_ids.add(category.id)
                    subcategories = (
                        db.query(Category)
                        .filter(Category.parent_id == category.id)
                        .all()
                    )
                    subcategory_ids = [
                        sub.id
                        for sub in subcategories
                    ]
                    subcategory_names = [
                        sub.name
                        for sub in subcategories
                    ]
                    selected_category_ids.update(subcategory_ids)
                    selected_category_names.update(subcategory_names)
                else:
                    selected_category_ids.add(category.id)
                    selected_category_names.add(category.name)

            category_filter = build_category_match_filter(
                list(selected_category_ids),
                list(selected_category_names),
            )
            if category_filter is not None:
                base_query = base_query.filter(category_filter)
                print(
                    f"🔍 카테고리 필터 적용: ids={len(selected_category_ids)} names={len(selected_category_names)}"
                )

        # ========== 가중치 기반 정확도 점수 ==========
        # 제목 매칭 점수
        title_score = case(
            # 제목 완전 일치 (최우선)
            (func.lower(Book.title) == query_lower, 1000),
            # 제목이 검색어로 시작
            (func.lower(Book.title).startswith(query_lower), 500),
            # 제목에 검색어 포함
            (func.lower(Book.title).contains(query_lower), 100),
            else_=0
        )
        
        # 저자 매칭 점수
        author_score = case(
            # 저자 완전 일치
            (func.lower(Book.author) == query_lower, 300),
            # 저자가 검색어로 시작
            (func.lower(Book.author).startswith(query_lower), 150),
            # 저자에 검색어 포함
            (func.lower(Book.author).contains(query_lower), 50),
            else_=0
        )
        
        # 출판사 매칭 점수
        publisher_score = case(
            (func.lower(Book.publisher).contains(query_lower), 10),
            else_=0
        )
        
        # 설명 매칭 점수
        description_score = case(
            (func.lower(Book.description).contains(query_lower), 5),
            else_=0
        )
        
        # 다중 키워드 보너스
        keyword_bonus = 0
        if len(keywords) > 1:
            for keyword in keywords:
                keyword_bonus += case(
                    (func.lower(Book.title).contains(keyword), 20),
                    (func.lower(Book.author).contains(keyword), 10),
                    else_=0
                )
        
        # 최종 관련도 점수 = 제목 + 저자 + 출판사 + 설명 + 키워드 보너스 + (평점 * 2)
        relevance_score = (
            title_score + 
            author_score + 
            publisher_score + 
            description_score + 
            keyword_bonus + 
            (Book.rating * 2)
        )

        # 전체 개수
        total = base_query.order_by(None).count()
        
        # 관련도 순으로 정렬하여 검색
        books = base_query.order_by(
            desc(relevance_score)
        ).offset(offset).limit(limit).all()

        # 디버깅 로그
        print(f"🔍 검색어: '{q}' ({len(keywords)}개 키워드), 타입: {search_type}")
        print(f"📊 검색 결과: {len(books)}건 / 전체 {total}건")
        if books:
            print(f"🥇 1순위: {books[0].title} (저자: {books[0].author})")
            if len(books) > 1:
                print(f"🥈 2순위: {books[1].title} (저자: {books[1].author})")
            if len(books) > 2:
                print(f"🥉 3순위: {books[2].title} (저자: {books[2].author})")

        return _set_public_cached_response(cache_key, {
            "success": True,
            "total": total,
            "limit": limit,
            "offset": offset,
            "search_type": search_type,
            "data": [serialize_book_summary(book) for book in books],
        }, PUBLIC_SEARCH_CACHE_TTL_SECONDS)

    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ 검색 실패: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="검색 실패")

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
    cache_key = _build_public_cache_key("related_books", book_id=book_id, limit=limit)
    cached = _get_public_cached_response(cache_key)
    if cached is not None:
        return cached

    current_book = db.query(Book).filter(Book.id == book_id).first()
    if not current_book:
        raise HTTPException(status_code=404, detail="Book not found")

    related_books = (
        db.query(Book)
        .options(load_only(*BOOK_SUMMARY_LOAD_ONLY))
        .filter(Book.theme == current_book.theme)
        .filter(Book.id != book_id)
        .order_by(func.random())
        .limit(limit)
        .all()
    )

    return _set_public_cached_response(cache_key, {
        "success": True,
        "current_book_theme": current_book.theme,
        "data": [serialize_book_summary(book) for book in related_books],
    }, PUBLIC_LIST_CACHE_TTL_SECONDS)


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
def get_book_detail(
    book_id: int,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    """도서 상세 조회"""
    book = BookService.get_book_by_id(db, book_id)

    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    book_data = serialize_book(book)
    book_data["match_score"] = None

    if current_user:
        can_use_personalization = PersonalizationConsentService.is_agreed(db, current_user.id)
        profile = PersonalizationService.get_profile(db, current_user.id) if can_use_personalization else None
        if profile:
            fit_result = PersonalizationService.score_book_fit(profile, book)
            book_data["match_score"] = fit_result.get("fit_score")

    return {
        "success": True,
        "data": book_data,
    }


@router.post("/{book_id}/track-view")
def track_book_detail_view(
    book_id: int,
    db: Session = Depends(get_db),
):
    """도서 상세 페이지 진입수 추적"""
    book = db.query(Book).filter(Book.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    book.click_count = int(book.click_count or 0) + 1
    db.commit()
    _invalidate_public_cache("popular_books:")

    return {
        "success": True,
        "book_id": book.id,
        "click_count": book.click_count,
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
