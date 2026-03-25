"""
AI 추천 API 엔드포인트
"""

import logging
import hashlib
import json
import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.models.book import Book
from app.models.ai_discussion_session import AIDiscussionSession
from app.services.recommendation_service import RecommendationService
from app.services.personalization_service import PersonalizationService
from app.services.personalization_consent_service import (
    PersonalizationConsentService,
    CONSENT_AGREED,
)
from app.services.ai_feature_service import AIFeatureService
from app.schemas.recommendation import (
    RecommendationRequest,
    RecommendationResponse,
    RecommendedBookResponse
)
from app.schemas.history import RecommendationHistoryListResponse
from app.schemas.personalization import (
    TasteProfileAnalyzeRequest,
    TasteProfileAnalyzeResponse,
    TasteProfileData,
    PersonalizationConsentUpdateRequest,
    PersonalizationConsentStatusResponse,
    PersonalizedCompareRequest,
    PersonalizedCompareResponse,
    PersonalizedBookFit,
    BookDiscussionRequest,
    BookDiscussionResponse,
    DiscussionHistoryItem,
    DiscussionHistoryTurn,
    DiscussionHistoryBook,
    DiscussionHistoryListResponse,
    DiscussionHistoryDetailResponse,
)

router = APIRouter()
logger = logging.getLogger(__name__)
HOME_PERSONALIZED_CACHE_TTL = timedelta(minutes=20)
HOME_PERSONALIZED_CACHE_STALE_TTL = timedelta(hours=6)
_home_personalized_cache: dict[str, tuple[datetime, datetime, RecommendationResponse]] = {}
HOME_PERSONALIZED_RECENT_TTL = timedelta(days=1)
HOME_PERSONALIZED_RECENT_MAX_IDS = 24
_home_personalized_recent_ids: dict[str, tuple[datetime, list[int]]] = {}

THEME_LABELS = {
    "work": "일과 커리어",
    "healing": "힐링",
    "growth": "성장",
    "goals": "목표 달성",
    "chat": "대화",
}
RECENT_BESTSELLER_WINDOW_DAYS = 90
DEFAULT_CHAT_RECOMMEND_BOOK_COUNT = 3
MAX_CHAT_RECOMMEND_BOOK_COUNT = 5
BOOK_COUNT_WORD_MAP = {
    "한": 1,
    "하나": 1,
    "두": 2,
    "둘": 2,
    "세": 3,
    "셋": 3,
    "네": 4,
    "넷": 4,
    "다섯": 5,
}
PREFERENCE_AXIS_ALIASES = {
    "growth": "growth",
    "성장": "growth",
    "self-improvement": "growth",
    "selfhelp": "growth",
    "self-help": "growth",
    "자기계발": "growth",
    "goals": "growth",
    "goal": "growth",
    "목표": "growth",
    "healing": "healing",
    "힐링": "healing",
    "위로": "healing",
    "essay": "healing",
    "에세이": "healing",
    "humanities": "humanities",
    "humanity": "humanities",
    "human": "humanities",
    "인문": "humanities",
    "philosophy": "humanities",
    "철학": "humanities",
    "history": "humanities",
    "역사": "humanities",
    "society": "humanities",
    "사회": "humanities",
    "사회과학": "humanities",
    "politics": "humanities",
    "정치": "humanities",
    "psychology": "humanities",
    "심리": "humanities",
    "science": "science",
    "과학": "science",
    "technology": "science",
    "기술": "science",
    "기술공학": "science",
    "ai": "science",
    "인공지능": "science",
    "economics": "economics",
    "economy": "economics",
    "경제": "economics",
    "business": "economics",
    "management": "economics",
    "경영": "economics",
    "경제경영": "economics",
    "finance": "economics",
    "investment": "economics",
    "investing": "economics",
    "투자": "economics",
    "art": "art",
    "arts": "art",
    "예술": "art",
    "design": "art",
    "디자인": "art",
    "novel": "healing",
    "소설": "healing",
    "essay": "healing",
    "에세이": "healing",
    "poetry": "healing",
    "시": "healing",
}
SENSITIVE_OFF_AXIS_AXES = {"economics", "art"}
REQUEST_AXIS_HINTS = {
    "humanities": ["인문", "철학", "역사", "사회", "정치", "심리"],
    "science": ["과학", "기술", "인공지능", "ai", "공학", "자연과학"],
    "growth": ["성장", "자기계발", "목표", "동기부여", "커리어"],
    "healing": ["힐링", "위로", "치유", "휴식", "에세이", "감성"],
    "economics": ["경제", "경영", "비즈니스", "투자", "재테크", "금융"],
    "art": ["예술", "미술", "음악", "디자인", "영화", "사진"],
}
REQUEST_STYLE_HINTS = {
    "reflective": ["삶", "인생", "생각", "의미", "가치", "질문", "마음", "내면", "사유", "돌아보"],
    "easy_read": ["술술", "쉽게", "편하게", "가볍게", "부담 없이", "읽기 좋은", "잘 읽히는"],
    "gentle": ["자극 덜", "자극은 덜", "잔잔", "차분", "부드럽", "편안", "위로", "힐링"],
    "growth_focus": ["성장", "나아가", "변화", "동기", "자기계발", "커리어", "영감"],
    "personal_fit": ["취향", "잘 맞는", "나한테 맞는", "내게 맞는", "가장 잘 맞는"],
}


def get_theme_label(theme: str | None) -> str:
    key = str(theme or "").strip().lower()
    return THEME_LABELS.get(key, str(theme or "추천"))


def _recent_bestseller_cutoff_date():
    return (datetime.now() - timedelta(days=RECENT_BESTSELLER_WINDOW_DAYS)).date()


def _is_recent_popular_book(book: Book) -> bool:
    published_date = getattr(book, "published_date", None)
    if not published_date or published_date < _recent_bestseller_cutoff_date():
        return False
    return bool(getattr(book, "is_popular", False)) or int(getattr(book, "click_count", 0) or 0) > 0


def _required_recent_popular_count(limit: int) -> int:
    if limit >= 5:
        return 3
    if limit >= 3:
        return 2
    return 1


def _enforce_recent_popular_mix(selected_books: list[Book], candidate_books: list[Book], limit: int) -> list[Book]:
    recent_candidates = [book for book in candidate_books if _is_recent_popular_book(book)]
    if not recent_candidates:
        return selected_books[:limit]

    required_recent = min(_required_recent_popular_count(limit), len(recent_candidates))
    ordered: list[Book] = []
    seen_ids: set[int] = set()

    for book in selected_books:
        if _is_recent_popular_book(book) and book.id not in seen_ids:
            ordered.append(book)
            seen_ids.add(book.id)
            if len(ordered) >= required_recent:
                break

    if len(ordered) < required_recent:
        for book in recent_candidates:
            if book.id in seen_ids:
                continue
            ordered.append(book)
            seen_ids.add(book.id)
            if len(ordered) >= required_recent:
                break

    for book in selected_books:
        if book.id in seen_ids:
            continue
        ordered.append(book)
        seen_ids.add(book.id)
        if len(ordered) >= limit:
            return ordered[:limit]

    for book in candidate_books:
        if book.id in seen_ids:
            continue
        ordered.append(book)
        seen_ids.add(book.id)
        if len(ordered) >= limit:
            break

    return ordered[:limit]


def _enforce_recent_popular_only(selected_books: list[Book], candidate_books: list[Book], limit: int) -> list[Book]:
    ordered: list[Book] = []
    seen_ids: set[int] = set()

    for book in selected_books:
        if not _is_recent_popular_book(book) or book.id in seen_ids:
            continue
        ordered.append(book)
        seen_ids.add(book.id)
        if len(ordered) >= limit:
            return ordered[:limit]

    for book in candidate_books:
        if not _is_recent_popular_book(book) or book.id in seen_ids:
            continue
        ordered.append(book)
        seen_ids.add(book.id)
        if len(ordered) >= limit:
            break

    return ordered[:limit]


def _extract_requested_book_count(message: str, explicit_count: int | None = None) -> int:
    if explicit_count is not None:
        return max(1, min(MAX_CHAT_RECOMMEND_BOOK_COUNT, int(explicit_count)))

    text = str(message or "").strip().lower()
    if not text:
        return DEFAULT_CHAT_RECOMMEND_BOOK_COUNT

    digit_match = re.search(r"(\d+)\s*(권|개)", text)
    if digit_match:
        return max(1, min(MAX_CHAT_RECOMMEND_BOOK_COUNT, int(digit_match.group(1))))

    for word, count in BOOK_COUNT_WORD_MAP.items():
        if re.search(rf"{word}\s*(권|개)", text) or re.search(rf"{word}(?:\s*권)?\s*(만\s*)?(추천|골라|뽑)", text):
            return count

    return DEFAULT_CHAT_RECOMMEND_BOOK_COUNT


def _canonical_preference_axis(value: str | None) -> str:
    raw = str(value or "").strip().lower().replace("_", "-")
    if not raw:
        return ""
    return PREFERENCE_AXIS_ALIASES.get(raw, raw)


def _extract_requested_axes(message: str) -> set[str]:
    text = str(message or "").strip().lower()
    if not text:
        return set()

    requested_axes: set[str] = set()
    for axis, hints in REQUEST_AXIS_HINTS.items():
        if any(hint.lower() in text for hint in hints):
            requested_axes.add(axis)
    return requested_axes


def _extract_request_style_tags(message: str) -> set[str]:
    text = str(message or "").strip().lower()
    if not text:
        return set()

    tags: set[str] = set()
    for tag, hints in REQUEST_STYLE_HINTS.items():
        if any(hint.lower() in text for hint in hints):
            tags.add(tag)
    return tags


def _extract_profile_preference_context(profile) -> dict:
    serialized = PersonalizationService.serialize_profile(profile)
    axis_weights: dict[str, float] = {}

    def _extract_names(key: str, limit: int, min_weight: float = 0.0) -> list[str]:
        values: list[str] = []
        for item in serialized.get(key, []):
            if not isinstance(item, dict):
                continue
            weight = float(item.get("weight", 0.0) or 0.0)
            if weight < min_weight:
                continue
            canonical = _canonical_preference_axis(item.get("name"))
            if canonical:
                axis_weights[canonical] = max(axis_weights.get(canonical, 0.0), weight)
            if canonical and canonical not in values:
                values.append(canonical)
            if len(values) >= limit:
                break
        return values

    preferred_themes = _extract_names("preferred_themes", 2, 0.2)
    preferred_categories = _extract_names("preferred_categories", 2, 0.18)
    preferred_keywords = [
        str(item.get("name", "")).strip().lower()
        for item in serialized.get("preferred_keywords", [])
        if isinstance(item, dict) and str(item.get("name", "")).strip()
    ][:8]
    avoided_themes = set(_extract_names("avoided_themes", 4))
    avoided_categories = set(_extract_names("avoided_categories", 6))

    labels: list[str] = []
    for key in ("preferred_categories", "preferred_themes"):
        for item in serialized.get(key, []):
            if not isinstance(item, dict):
                continue
            localized = _localize_compare_text(str(item.get("name", "")).strip())
            localized = localized.replace("경제/경영", "경제").strip()
            if localized and localized not in labels:
                labels.append(localized)
            if len(labels) >= 3:
                break
        if len(labels) >= 3:
            break

    return {
        "preferred_themes": preferred_themes,
        "preferred_categories": preferred_categories,
        "preferred_axes": set(preferred_themes + preferred_categories),
        "preferred_keywords": set(preferred_keywords),
        "avoided_axes": set(avoided_themes) | set(avoided_categories),
        "preference_labels": labels,
        "axis_weights": axis_weights,
        "priority_axes": [axis for axis, _ in sorted(axis_weights.items(), key=lambda item: item[1], reverse=True)[:2]],
    }


def _extract_book_axes(book: Book) -> tuple[str, set[str], set[str]]:
    theme = _canonical_preference_axis(getattr(book, "theme", ""))
    categories = {
        _canonical_preference_axis(value)
        for value in PersonalizationService._split_tags(getattr(book, "category", ""))
    }
    categories.discard("")
    keywords = {
        str(token).strip().lower()
        for token in PersonalizationService._extract_book_keywords(book)
        if str(token).strip()
    }
    return theme, categories, keywords


def _extract_keyword_axes(keywords: set[str]) -> set[str]:
    keyword_axis_map = {
        "humanities": ["인문", "철학", "역사", "사회", "정치", "심리", "사유", "논술", "문해력"],
        "science": ["과학", "기술", "인공지능", "ai", "공학", "우주"],
        "growth": ["성장", "자기계발", "목표", "루틴", "동기", "습관"],
        "healing": ["힐링", "위로", "에세이", "소설", "시집", "감정", "마음", "휴식"],
        "economics": ["경제", "경영", "투자", "포트폴리오", "주식", "재테크", "금융", "돈", "부동산", "자산"],
        "art": ["예술", "미술", "디자인", "뮤지컬", "시집", "사진", "그림"],
    }
    resolved: set[str] = set()
    for keyword in keywords:
        compact = str(keyword).strip().lower()
        if not compact:
            continue
        for axis, signals in keyword_axis_map.items():
            if any(signal.lower() in compact for signal in signals):
                resolved.add(axis)
    return resolved


def _extract_book_surface_axes(book: Book) -> set[str]:
    surface_text = " ".join(
        [
            str(getattr(book, "title", "") or ""),
            str(getattr(book, "category", "") or ""),
            str(getattr(book, "theme", "") or ""),
        ]
    ).lower()
    resolved: set[str] = set()
    for axis, hints in REQUEST_AXIS_HINTS.items():
        if any(hint.lower() in surface_text for hint in hints):
            resolved.add(axis)
    return resolved


def _score_book_request_alignment(book: Book, requested_axes: set[str], style_tags: set[str]) -> int:
    theme, categories, keywords = _extract_book_axes(book)
    keyword_axes = _extract_keyword_axes(keywords)
    surface_axes = _extract_book_surface_axes(book)
    axis_hits = ({theme} | categories | keyword_axes | surface_axes) - {""}
    title_text = str(getattr(book, "title", "") or "").lower()
    description_text = str(getattr(book, "description", "") or "").strip().lower()
    text = " ".join(
        [
            title_text,
            str(getattr(book, "category", "") or ""),
            description_text,
        ]
    ).lower()

    score = 0
    easy_positive_tokens = ["에세이", "소설", "편지", "일상", "산문", "위로", "부엌", "외로움", "감정", "조각들", "발라드", "시집"]
    dense_academic_tokens = ["원서발췌", "학설", "탐구", "교재", "훈련", "개론", "총론", "강의", "주해", "영문판"]

    if requested_axes:
        if theme and theme in requested_axes:
            score += 90
        if categories & requested_axes:
            score += 100
        if surface_axes & requested_axes:
            score += 45
        if not (({theme} | categories | surface_axes) & requested_axes):
            score -= 140
        off_axis_hits = (axis_hits - requested_axes) & {"science", "economics", "art"}
        if off_axis_hits and not (requested_axes & off_axis_hits):
            score -= 55 * len(off_axis_hits)

    if "reflective" in style_tags:
        if axis_hits & {"humanities", "healing", "growth"}:
            score += 35
        if any(token in text for token in ["삶", "인생", "의미", "가치", "마음", "내면", "철학", "사유", "행복", "고독", "질문", "역사", "인간", "자유", "문명", "사회", "진실", "세계", "존엄", "영적"]):
            score += 45
        if requested_axes & {"humanities"} and not any(token in text for token in ["삶", "인생", "의미", "가치", "마음", "내면", "철학", "사유", "행복", "고독", "질문", "역사", "인간", "자유", "문명", "사회", "진실", "세계", "존엄", "영적"]):
            score -= 70
        if any(token in text for token in ["초등", "어린이", "아동", "수학", "과학", "실무", "자동차", "정비", "미로", "문제집"]):
            score -= 120
        if any(token in text for token in ["야구", "스포츠", "맛집", "후식", "식탁", "여행", "미식", "요리", "브랜딩", "브랜드", "마케팅", "ai", "인공지능", "기술", "공학", "회사", "직장", "취업", "안내서"]):
            score -= 110
        if any(token in text for token in ["데이트", "첫사랑", "로맨스", "연애"]):
            score -= 120

    if "easy_read" in style_tags:
        if axis_hits & {"healing", "humanities"}:
            score += 30
        if any(token in text for token in easy_positive_tokens):
            score += 35
        if any(token in text for token in ["난해", "심오", "전문", "실무", "정비", "수학", "미로", "문제집", "경정비"]):
            score -= 95
        if any(token in text for token in ["브랜딩", "브랜드", "마케팅", "인공지능", "기술", "공학", "자동차", "정비", "특별판", "포토카드", "아크릴", "시즌", "회사", "직장", "취업", "안내서"]):
            score -= 100
        if not any(token in text for token in easy_positive_tokens):
            score -= 65

    if "gentle" in style_tags:
        if axis_hits & {"healing", "humanities"}:
            score += 35
        if any(token in text for token in ["잔잔", "차분", "부드럽", "편안", "위로", "일상", "감정", "마음"]):
            score += 30
        if any(token in text for token in ["스릴러", "복수", "잔혹", "대반전", "범죄", "악마", "공포", "추격"]):
            score -= 140
        if any(token in text for token in ["특별판", "포토카드", "아크릴", "시즌", "브랜딩", "마케팅", "인공지능", "기술", "공학", "자동차", "정비", "회사", "직장", "취업", "안내서"]):
            score -= 110
        if not any(token in text for token in easy_positive_tokens):
            score -= 55

    if "growth_focus" in style_tags:
        if axis_hits & {"growth", "humanities", "healing"}:
            score += 35
        if any(token in text for token in ["성장", "변화", "통찰", "습관", "자기", "인생", "마음"]):
            score += 30
        if any(token in text for token in ["스릴러", "복수", "범죄", "공포"]):
            score -= 110
        if any(token in text for token in ["정치", "음모론", "거짓말", "혐오", "민주주의", "1등급", "수능", "기출", "내신", "필기", "문제"]):
            score -= 110

    if any(token in text for token in ["초등", "어린이", "아동", "유아", "청소년", "학습", "문제집", "교재", "미로", "1등급", "수능", "기출", "내신", "필기"]):
        score -= 130

    if any(token in text for token in ["자동차", "정비", "실무", "자격증", "수험", "문제집", "미로", "워크북"]):
        score -= 120

    if "personal_fit" in style_tags:
        if axis_hits & {"growth", "humanities", "healing"}:
            score += 40
        if any(token in text for token in ["불안", "마음", "인생", "행복", "관계", "심리", "어른", "삶", "회복", "위로", "편지", "외로움", "태도"]):
            score += 35
        if any(token in text for token in ["야구", "스포츠", "정치", "투쟁", "시민", "브랜딩", "마케팅", "인공지능", "기술", "미식", "맛", "농사", "창업", "회사", "직장", "취업", "안내서", "에로", "만화", "악역", "전생", "복수", "스릴러"]):
            score -= 120
        if not any(token in text for token in ["불안", "마음", "인생", "행복", "관계", "심리", "어른", "삶", "회복", "위로", "편지", "외로움", "태도"]):
            score -= 60

    if style_tags & {"reflective", "easy_read", "gentle", "personal_fit"} and any(token in text for token in dense_academic_tokens):
        score -= 120

    if (
        any(token in title_text for token in ["세트", "전집", "전권", "특별판", "포토카드", "아크릴", "굿즈", "백과"])
        or re.search(r"\d+\s*~\s*\d+\s*권", title_text)
        or re.search(r"전\s*\d+\s*권", title_text)
    ):
        score -= 220

    if len(description_text) < 40:
        score -= 80

    if any(token in title_text for token in ["10대", "청소년", "반드시 알아야 할"]):
        score -= 130

    return score


def _score_book_preference_axes(book: Book, context: dict | None) -> float:
    if not context:
        return 0.0

    axis_weights: dict[str, float] = context.get("axis_weights", {}) or {}
    if not axis_weights:
        return 0.0

    theme, categories, _ = _extract_book_axes(book)
    surface_axes = _extract_book_surface_axes(book)
    matched_axes = ({theme} | categories | surface_axes) & set(axis_weights.keys())
    if not matched_axes:
        return 0.0

    weighted = sorted((axis_weights.get(axis, 0.0) for axis in matched_axes), reverse=True)
    return sum(weighted[:2]) * 100.0


def _request_alignment_floor(requested_axes: set[str], style_tags: set[str]) -> int:
    floor = -140
    if style_tags:
        floor = max(floor, 10)
    if "growth_focus" in style_tags:
        floor = max(floor, 15)
    if {"easy_read", "gentle"} & style_tags:
        floor = max(floor, 25)
    if requested_axes & {"humanities"} and "reflective" in style_tags:
        floor = max(floor, 35)
    return floor


def _book_matches_hard_preferences(book: Book, context: dict, fit_score: float) -> bool:
    theme, categories, keywords = _extract_book_axes(book)
    preferred_axes: set[str] = context.get("preferred_axes", set())
    preferred_keywords: set[str] = context.get("preferred_keywords", set())

    if theme and theme in preferred_axes:
        return True
    if categories & preferred_axes:
        return True
    if preferred_keywords and keywords & preferred_keywords and fit_score >= 55:
        return True
    if not preferred_axes and fit_score >= 68:
        return True
    return False


def _book_matches_requested_axes(book: Book, requested_axes: set[str]) -> bool:
    if not requested_axes:
        return True

    theme, categories, _ = _extract_book_axes(book)
    surface_axes = _extract_book_surface_axes(book)
    if theme and theme in requested_axes:
        return True
    if categories & requested_axes:
        return True

    return bool(surface_axes & requested_axes)


def _book_hits_excluded_axis(book: Book, context: dict) -> bool:
    theme, categories, _ = _extract_book_axes(book)
    _, _, keywords = _extract_book_axes(book)
    avoided_axes: set[str] = context.get("avoided_axes", set())
    preferred_axes: set[str] = context.get("preferred_axes", set())

    if theme and theme in avoided_axes:
        return True
    if categories & avoided_axes:
        return True

    sensitive_hits = ({theme} | categories | _extract_keyword_axes(keywords)) & SENSITIVE_OFF_AXIS_AXES
    if sensitive_hits and not (sensitive_hits & preferred_axes):
        return True
    return False


def _fetch_recent_axis_books(
    db: Session,
    *,
    requested_axes: set[str],
    profile,
    exclude_ids: set[int],
    limit: int,
    preference_context: dict | None,
    style_tags: set[str] | None = None,
) -> tuple[list[Book], dict[int, dict]]:
    if not requested_axes or limit <= 0:
        return [], {}
    alignment_floor = _request_alignment_floor(requested_axes, style_tags or set())

    recent_books = (
        db.query(Book)
        .filter(Book.published_date >= _recent_bestseller_cutoff_date())
        .order_by(
            Book.published_date.desc(),
            Book.is_popular.desc(),
            Book.click_count.desc(),
            Book.review_count.desc(),
            Book.rating.desc(),
            Book.id.desc(),
        )
        .limit(max(60, limit * 20))
        .all()
    )

    fit_detail_map: dict[int, dict] = {}
    filtered: list[tuple[Book, float]] = []
    for book in recent_books:
        if book.id in exclude_ids:
            continue
        if not _book_matches_requested_axes(book, requested_axes):
            continue
        alignment_score = _score_book_request_alignment(book, requested_axes, style_tags or set())
        if alignment_score < alignment_floor:
            continue
        if profile and preference_context:
            scored = PersonalizationService.score_book_fit(profile, book)
            fit_detail_map[book.id] = scored
            if _book_hits_excluded_axis(book, preference_context):
                continue
            score = float(scored.get("fit_score", 0.0)) + float(alignment_score)
        else:
            score = float(getattr(book, "rating", 0.0) or 0.0) * 10.0 + float(alignment_score)
        filtered.append((book, score))

    filtered.sort(
        key=lambda row: (
            -row[1],
            -int(getattr(row[0], "click_count", 0) or 0),
            -int(getattr(row[0], "review_count", 0) or 0),
            -float(getattr(row[0], "rating", 0.0) or 0.0),
            -((getattr(row[0], "published_date", None) or datetime.min.date()).toordinal()),
            -int(getattr(row[0], "id", 0) or 0),
        )
    )

    return [book for book, _ in filtered[:limit]], fit_detail_map


def _fetch_recent_profile_aligned_books(
    db: Session,
    *,
    profile,
    exclude_ids: set[int],
    limit: int,
    preference_context: dict | None,
    requested_axes: set[str] | None = None,
    style_tags: set[str] | None = None,
) -> tuple[list[Book], dict[int, dict]]:
    if not profile or not preference_context or limit <= 0:
        return [], {}
    alignment_floor = _request_alignment_floor(requested_axes or set(), style_tags or set())

    recent_books = (
        db.query(Book)
        .filter(Book.published_date >= _recent_bestseller_cutoff_date())
        .order_by(
            Book.published_date.desc(),
            Book.is_popular.desc(),
            Book.click_count.desc(),
            Book.review_count.desc(),
            Book.rating.desc(),
            Book.id.desc(),
        )
        .limit(max(80, limit * 24))
        .all()
    )

    fit_detail_map: dict[int, dict] = {}
    filtered: list[tuple[Book, dict]] = []
    for book in recent_books:
        if book.id in exclude_ids:
            continue
        alignment_score = _score_book_request_alignment(book, requested_axes or set(), style_tags or set())
        if alignment_score < alignment_floor:
            continue
        scored = PersonalizationService.score_book_fit(profile, book)
        fit_detail_map[book.id] = scored
        if _book_hits_excluded_axis(book, preference_context):
            continue
        if not _book_matches_hard_preferences(book, preference_context, float(scored.get("fit_score", 0.0))):
            continue
        filtered.append((book, scored))

    filtered.sort(
        key=lambda row: (
            -_score_book_request_alignment(row[0], requested_axes or set(), style_tags or set()),
            -float(row[1].get("fit_score", 0.0)),
            -int(getattr(row[0], "click_count", 0) or 0),
            -int(getattr(row[0], "review_count", 0) or 0),
            -float(getattr(row[0], "rating", 0.0) or 0.0),
            -((getattr(row[0], "published_date", None) or datetime.min.date()).toordinal()),
            -int(getattr(row[0], "id", 0) or 0),
        )
    )

    return [book for book, _ in filtered[:limit]], fit_detail_map


def _build_curated_recent_candidate_books(
    db: Session,
    *,
    profile,
    exclude_ids: set[int],
    limit: int,
    preference_context: dict | None,
    requested_axes: set[str],
    style_tags: set[str],
) -> tuple[list[Book], dict[int, dict]]:
    if limit <= 0:
        return [], {}

    alignment_floor = _request_alignment_floor(requested_axes, style_tags)
    recent_books = (
        db.query(Book)
        .filter(Book.published_date >= _recent_bestseller_cutoff_date())
        .order_by(
            Book.published_date.desc(),
            Book.is_popular.desc(),
            Book.click_count.desc(),
            Book.review_count.desc(),
            Book.rating.desc(),
            Book.id.desc(),
        )
        .limit(max(240, limit * 18))
        .all()
    )

    fit_detail_map: dict[int, dict] = {}
    ranked_rows: list[tuple[float, int, float, float, Book]] = []

    for book in recent_books:
        if book.id in exclude_ids:
            continue
        if requested_axes and not _book_matches_requested_axes(book, requested_axes):
            continue

        alignment_score = _score_book_request_alignment(book, requested_axes, style_tags)
        if alignment_score < alignment_floor:
            continue

        if preference_context and _book_hits_excluded_axis(book, preference_context):
            continue

        preference_score = _score_book_preference_axes(book, preference_context)
        fit_score = 0.0
        if profile:
            scored = PersonalizationService.score_book_fit(profile, book)
            fit_detail_map[book.id] = scored
            fit_score = float(scored.get("fit_score", 0.0))

        total_score = (
            float(alignment_score) * 3.0
            + float(preference_score)
            + float(fit_score)
            + float(int(getattr(book, "click_count", 0) or 0)) * 0.05
            + float(int(getattr(book, "review_count", 0) or 0)) * 0.1
            + float(getattr(book, "rating", 0.0) or 0.0) * 8.0
        )
        ranked_rows.append((total_score, alignment_score, preference_score, fit_score, book))

    ranked_rows.sort(
        key=lambda row: (
            -row[0],
            -row[1],
            -row[2],
            -row[3],
            -int(getattr(row[4], "click_count", 0) or 0),
            -int(getattr(row[4], "review_count", 0) or 0),
            -float(getattr(row[4], "rating", 0.0) or 0.0),
            -((getattr(row[4], "published_date", None) or datetime.min.date()).toordinal()),
            -int(getattr(row[4], "id", 0) or 0),
        )
    )

    return [book for _, _, _, _, book in ranked_rows[:limit]], fit_detail_map


def _build_personalized_recommend_reason(book: Book, scored: dict | None, context: dict) -> str:
    labels = [label for label in context.get("preference_labels", []) if label][:2]
    facets = (scored or {}).get("facet_scores") or {}
    detail_parts: list[str] = []

    if float(facets.get("theme", 0.0) or 0.0) >= 60:
        detail_parts.append("선호 테마와의 결이 분명합니다")
    if float(facets.get("category", 0.0) or 0.0) >= 55:
        detail_parts.append("자주 읽는 카테고리와 잘 맞닿아 있습니다")
    if float(facets.get("keyword", 0.0) or 0.0) >= 50:
        detail_parts.append("관심 키워드가 여러 지점에서 겹칩니다")

    if not detail_parts:
        fit_reason = str((scored or {}).get("fit_reason") or "").strip()
        if fit_reason and fit_reason != "추천 데이터 기반으로 선별했습니다":
            detail_parts.append(fit_reason)

    if _is_recent_popular_book(book):
        detail_parts.append("최근 인기 도서 안에서도 취향 적합도가 높습니다")

    if labels:
        intro = f"{'·'.join(labels)} 성향과 가장 가깝습니다."
    else:
        intro = "지금의 독서 성향과 가장 가깝습니다."

    if detail_parts:
        return f"{intro} {detail_parts[0]}."
    return f"{intro} 최신 인기 도서 중에서도 취향 적합도가 높아 우선 추천합니다."


def _clean_compare_phrase(value: str | None) -> str:
    text = _localize_compare_text(value)
    if not text:
        return ""
    return text.rstrip(".! ") + "."


def _clean_compare_fragment(value: str | None) -> str:
    text = _localize_compare_text(value)
    if not text:
        return ""
    return text.rstrip(".! ")


def _to_nominalized_compare_phrase(text: str) -> str:
    value = text.strip().rstrip(".! ")
    replacements = [
        ("될 수 있습니다", "될 수 있다는"),
        ("할 수 있습니다", "할 수 있다는"),
        ("있을 수 있습니다", "있을 수 있다는"),
        ("없을 수 있습니다", "없을 수 있다는"),
        ("적합하지 않을 수 있습니다", "적합하지 않을 수 있다는"),
        ("적합할 수 있습니다", "적합할 수 있다는"),
        ("도움이 될 수 있습니다", "도움이 될 수 있다는"),
        ("제공할 수 있습니다", "제공할 수 있다는"),
        ("제공합니다", "제공한다는"),
        ("도와줍니다", "도와준다는"),
        ("보여줍니다", "보여준다는"),
        ("다룹니다", "다룬다는"),
        ("전합니다", "전한다는"),
        ("이룹니다", "이룬다는"),
        ("줍니다", "준다는"),
        ("됩니다", "된다는"),
        ("있습니다", "있다는"),
        ("없습니다", "없다는"),
        ("입니다", "이라는"),
        ("합니다", "한다는"),
        ("읽힙니다", "읽힌다는"),
    ]
    for src, dst in replacements:
        if value.endswith(src):
            return value[: -len(src)] + dst
    return value


def _compose_compare_reason_sentence(prefix: str, fragment: str, ending: str) -> str:
    normalized = _to_nominalized_compare_phrase(fragment)
    if not normalized:
        return ""
    return f"{prefix} {normalized} 점이 {ending}"


def _localize_compare_text(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""

    replacements: list[tuple[str, str]] = [
        (r"\btaste profile\b", "독서 성향"),
        (r"\breading preference\b", "독서 취향"),
        (r"\breading style\b", "독서 스타일"),
        (r"\bfit score\b", "적합도"),
        (r"\btheme\b", "테마"),
        (r"\bcategory\b", "카테고리"),
        (r"\bprofile\b", "성향"),
        (r"\bpreference\b", "취향"),
        (r"\bwork\b", "일과 커리어"),
        (r"\bhealing\b", "힐링"),
        (r"\bgrowth\b", "성장"),
        (r"\bgoals?\b", "목표 달성"),
        (r"\brelationship\b", "관계"),
        (r"\blove\b", "사랑"),
        (r"\blife\b", "삶"),
        (r"\bpsychology\b", "심리"),
        (r"\bhumanities\b", "인문"),
        (r"\bhuman\b", "인문"),
        (r"\bsociety\b", "사회"),
        (r"\bsocial\b", "사회"),
        (r"\beconomics?\b", "경제/경영"),
        (r"\bbusiness\b", "경제/경영"),
        (r"\bmanagement\b", "경제/경영"),
        (r"\bscience\b", "과학"),
        (r"\bhistory\b", "역사"),
        (r"\bphilosophy\b", "철학"),
        (r"\bnovel\b", "소설"),
        (r"\bessay\b", "에세이"),
        (r"\bpoetry\b", "시"),
        (r"\bself-help\b", "자기계발"),
        (r"\bselfhelp\b", "자기계발"),
        (r"\btravel\b", "여행"),
        (r"\bhealth\b", "건강"),
        (r"\bpractical\b", "실용적인"),
        (r"\banalytical\b", "분석적인"),
        (r"\breflective\b", "사유적인"),
        (r"\bimmersive\b", "몰입감 있는"),
        (r"\bemotional\b", "감정적인"),
        (r"\bgentle\b", "부드러운"),
        (r"\blight\b", "가볍게 읽히는"),
        (r"\bdense\b", "밀도 높은"),
        (r"\bslow-paced\b", "차분한 호흡의"),
        (r"\bfast-paced\b", "빠른 호흡의"),
        (r"\bsteady\b", "안정적인"),
        (r"\binspiring\b", "동기부여가 되는"),
        (r"\bmotivational\b", "동기부여형"),
    ]

    for pattern, replacement in replacements:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)

    return re.sub(r"\s+", " ", text).strip()


def _make_unique_compare_comment(
    comment: str,
    existing_comments: set[str],
    *,
    is_recommended: bool,
    fit_score: float,
    blended_fit_score: float | None,
) -> str:
    if comment not in existing_comments:
        return comment

    score_text = f"{(blended_fit_score if blended_fit_score is not None else fit_score):.1f}점"
    lines = [line.strip() for line in comment.split("\n") if line.strip()]
    if not lines:
        return comment

    first_line_candidates = [
        "해당 도서는 비교군 안에서 지금의 취향과 맞물리는 지점이 비교적 선명하게 드러나는 편입니다."
        if is_recommended else
        "해당 도서는 비교군 안에서 취향에 따라 체감 차이가 더 분명하게 갈릴 수 있는 선택지입니다.",
        "이 도서는 성향 포인트가 또렷해, 비교해 볼수록 장단점이 명확하게 읽히는 편입니다.",
        f"현재 {score_text} 적합도를 기준으로 볼 때, 이 도서는 다른 후보와는 결이 다른 선택지로 해석할 수 있습니다.",
    ]

    for candidate in first_line_candidates:
        updated_lines = list(lines)
        updated_lines[0] = candidate
        updated = "\n".join(updated_lines[:5])
        if updated not in existing_comments:
            return updated

    lines[-1] = f"비교군 안에서는 현재 {score_text} 적합도를 기준으로 다른 후보와 구분되는 포인트가 비교적 분명하게 보입니다."
    return "\n".join(lines[:5])


def _build_personalized_compare_summary(winner: dict[str, object]) -> str:
    score_value = winner.get("blended_fit_score")
    if score_value is None:
        score_value = winner.get("fit_score")
    try:
        score_text = f"{float(score_value):.1f}점"
    except (TypeError, ValueError):
        score_text = "높은 점수"

    primary_reason = _clean_compare_phrase(
        (winner.get("ai_pros") or [None])[0] if isinstance(winner.get("ai_pros"), list) else winner.get("fit_reason")
    ) or _clean_compare_phrase(str(winner.get("fit_reason") or ""))

    if primary_reason:
        return (
            f"현재 비교군에서는 이 도서가 가장 높은 적합도인 {score_text}를 보여, 추천 도서로 우선 선택되었습니다. "
            f"특히 {primary_reason[0].lower() + primary_reason[1:] if len(primary_reason) > 1 else primary_reason}는 점이 지금의 독서 성향과 잘 맞닿아 있습니다."
        )

    return (
        f"현재 비교군에서는 이 도서가 가장 높은 적합도인 {score_text}를 보여, 추천 도서로 우선 선택되었습니다. "
        "관심 주제와 읽기 흐름이 비교적 안정적으로 맞물려, 지금의 취향에 가장 무난하게 이어질 가능성이 높습니다."
    )


def _build_personalized_compare_comment(
    *,
    fit_score: float,
    blended_fit_score: float | None,
    fit_reason: str,
    ai_pros: list[str],
    ai_cons: list[str],
    is_recommended: bool,
) -> str:
    score_value = blended_fit_score if blended_fit_score is not None else fit_score
    score_text = f"{score_value:.1f}점"
    lines: list[str] = []

    if is_recommended:
        lines.append("이 책은 지금 비교한 도서들 가운데 현재의 취향과 가장 안정적으로 맞닿아 있어, 우선 추천하기 좋은 선택지로 보입니다.")
    else:
        lines.append("이 책은 비교 대상 가운데 결이 분명한 편이라, 취향이 맞는다면 더 선명한 만족감을 줄 수 있는 도서입니다.")

    if score_value >= 75:
        lines.append(f"현재 적합도는 {score_text}로 높은 편이라, 사용자의 독서 성향과 자연스럽게 이어질 가능성이 큽니다.")
    elif score_value >= 55:
        lines.append(f"현재 적합도는 {score_text} 수준으로, 지금의 관심사와 읽기 흐름에 무난하게 스며들 가능성이 있습니다.")
    else:
        lines.append(f"현재 적합도는 {score_text}로 아주 높은 편은 아니지만, 특정 주제나 읽는 목적이 분명하다면 충분히 매력적으로 다가올 수 있습니다.")

    primary_reason = _clean_compare_fragment(ai_pros[0] if ai_pros else fit_reason)
    if primary_reason:
        lines.append(
            _compose_compare_reason_sentence(
                "특히",
                primary_reason[0].lower() + primary_reason[1:] if len(primary_reason) > 1 else primary_reason,
                "지금의 관심사와 자연스럽게 이어집니다.",
            )
        )
    else:
        lines.append("읽는 흐름과 관심 주제가 자연스럽게 이어져, 비교 과정에서도 무리 없이 손이 갈 만한 책으로 읽힙니다.")

    secondary_reason = _clean_compare_fragment(ai_pros[1] if len(ai_pros) > 1 else "")
    if secondary_reason:
        lines.append(
            _compose_compare_reason_sentence(
                "또한",
                secondary_reason[0].lower() + secondary_reason[1:] if len(secondary_reason) > 1 else secondary_reason,
                "이 책의 강점으로 볼 수 있습니다.",
            )
        )
    else:
        lines.append("몰입감과 정보 밀도의 균형도 비교적 안정적이라, 지금 찾는 독서 경험에 잘 맞을 가능성이 큽니다.")

    caution = _clean_compare_fragment(ai_cons[0] if ai_cons else "")
    if caution:
        lines.append(
            _compose_compare_reason_sentence(
                "다만",
                caution[0].lower() + caution[1:] if len(caution) > 1 else caution,
                "미리 염두에 두고 고르는 편이 좋습니다.",
            )
        )
    else:
        lines.append("다만 기대하는 읽기 리듬이나 난이도에 따라 체감 만족도는 달라질 수 있으니, 취향 포인트를 함께 보는 편이 좋습니다.")

    return "\n".join(lines[:5])


def _build_home_personalized_cache_key(user_id: int, limit: int, profile) -> str:
    if profile is None:
        profile_sig = "no_profile"
    else:
        updated_at = getattr(profile, "updated_at", None)
        updated_text = updated_at.isoformat() if updated_at else ""
        version_text = str(getattr(profile, "profile_version", ""))
        summary_text = str(getattr(profile, "profile_summary", "") or "")
        summary_hash = hashlib.md5(summary_text.encode("utf-8")).hexdigest()[:8]
        profile_sig = f"v={version_text}|u={updated_text}|s={summary_hash}"
    return f"user={user_id}|limit={limit}|{profile_sig}"


def _get_cached_home_personalized_response(
    cache_key: str,
    allow_stale: bool = False,
) -> RecommendationResponse | None:
    cached = _home_personalized_cache.get(cache_key)
    if not cached:
        return None

    fresh_until, stale_until, response = cached
    now = datetime.utcnow()
    if now >= stale_until:
        _home_personalized_cache.pop(cache_key, None)
        return None
    if allow_stale:
        return response
    if now < fresh_until:
        return response
    return None


def _set_cached_home_personalized_response(cache_key: str, response: RecommendationResponse) -> None:
    if len(_home_personalized_cache) > 256:
        now = datetime.utcnow()
        expired_keys = [key for key, (_, stale_until, _) in _home_personalized_cache.items() if stale_until <= now]
        for key in expired_keys:
            _home_personalized_cache.pop(key, None)
        if len(_home_personalized_cache) > 256:
            _home_personalized_cache.clear()

    now = datetime.utcnow()
    _home_personalized_cache[cache_key] = (
        now + HOME_PERSONALIZED_CACHE_TTL,
        now + HOME_PERSONALIZED_CACHE_STALE_TTL,
        response,
    )


def _get_recent_home_personalized_ids(cache_key: str) -> list[int]:
    entry = _home_personalized_recent_ids.get(cache_key)
    if not entry:
        return []

    expires_at, ids = entry
    if datetime.utcnow() >= expires_at:
        _home_personalized_recent_ids.pop(cache_key, None)
        return []

    return [int(book_id) for book_id in ids if isinstance(book_id, int) or str(book_id).isdigit()]


def _set_recent_home_personalized_ids(cache_key: str, selected_ids: list[int]) -> None:
    current_ids = _get_recent_home_personalized_ids(cache_key)
    merged: list[int] = []
    for book_id in selected_ids + current_ids:
        if book_id in merged:
            continue
        merged.append(int(book_id))
        if len(merged) >= HOME_PERSONALIZED_RECENT_MAX_IDS:
            break

    _home_personalized_recent_ids[cache_key] = (
        datetime.utcnow() + HOME_PERSONALIZED_RECENT_TTL,
        merged,
    )


def _ordered_books_by_ids(db: Session, book_ids: list[int]) -> list[Book]:
    if not book_ids:
        return []
    books = db.query(Book).filter(Book.id.in_(book_ids)).all()
    book_map = {book.id: book for book in books}
    return [book_map[book_id] for book_id in book_ids if book_id in book_map]


def _build_followup_direct_reply(user_message: str, books: list[Book]) -> str | None:
    if not books:
        return None

    if RecommendationService.is_reason_question(user_message):
        top_titles = [book.title for book in books[:3] if book.title]
        titles_text = ", ".join([f"'{title}'" for title in top_titles]) if top_titles else "직전 추천 도서"
        return (
            f"직전에 추천드린 {titles_text}는 질문에 담긴 키워드와 분위기를 우선 맞춰 고른 결과예요. "
            "원하시면 지금 기준을 더 좁혀서 완전히 다른 결의 책으로 다시 골라드릴게요."
        )

    target_index = RecommendationService.extract_followup_book_index(user_message)
    if target_index is not None and 0 <= target_index < len(books):
        book = books[target_index]
        summary = RecommendationService.trim_text(book.description or "", limit=180)
        if summary:
            return (
                f"{target_index + 1}번째로 추천드린 '{book.title}'는 {summary} "
                "이런 방향의 책이에요."
            )
            return (
                f"{target_index + 1}번째 책 '{book.title}'은 '{book.author}' 저자의 도서이고, "
                f"테마는 '{get_theme_label(book.theme)}'에 가까워요."
            )

    return None


def _build_followup_context_note(latest_books: list[Book]) -> str:
    if not latest_books:
        return ""
    lines = [
        f"- {index + 1}번째 | 제목={book.title} | 저자={book.author} | 테마={get_theme_label(book.theme)} | 요약={RecommendationService.trim_text(book.description or '', 120)}"
        for index, book in enumerate(latest_books[:5])
    ]
    joined = "\n".join(lines)
    return (
        "사용자는 직전 추천 결과에 대해 후속 질문 중입니다. "
        "새로운 추천을 강제로 하지 말고 아래 목록을 기준으로 먼저 답하세요.\n"
        f"{joined}"
    )


def _build_conversational_recommendation_message(
    user_message: str,
    base_message: str,
    selected_books: list[Book],
    fallback_applied: bool,
) -> str:
    normalized_message = RecommendationService.trim_text(user_message, limit=120)
    lower = (user_message or "").lower()
    titles = [book.title for book in selected_books if getattr(book, "title", None)]
    first_theme = (selected_books[0].theme or "").lower() if selected_books else ""
    seed_source = f"{normalized_message}|{'|'.join(titles[:3])}|{first_theme}"
    seed_value = int(hashlib.md5(seed_source.encode("utf-8")).hexdigest()[:8], 16)

    def pick(options: list[str], offset: int = 0) -> str:
        if not options:
            return ""
        return options[(seed_value + offset) % len(options)]

    emotion_openers = [
        "지금 마음이 많이 소모된 상태일 수 있겠어요. 너무 무리하지 않는 흐름으로 골라봤어요.",
        "요즘 감정 에너지가 떨어질 때는 읽기 부담이 덜한 책이 더 도움이 되더라고요.",
        "마음 정리가 필요한 시점으로 보여서, 감정선을 해치지 않는 방향으로 추렸어요.",
    ]
    love_openers = [
        "관계와 감정 결을 중요하게 보고 계신 것 같아 그 결에 맞춰 골랐어요.",
        "사랑/관계 맥락은 미세한 온도차가 중요해서 감정선 중심으로 추렸어요.",
        "연애나 관계 이야기는 공감 포인트가 핵심이라 그 부분이 강한 책을 우선 뽑았어요.",
    ]
    work_openers = [
        "당장 적용 가능한 관점이 필요해 보여서 실전형 책 위주로 구성했어요.",
        "업무/커리어에 바로 연결되는 책을 우선순위로 두고 추천했어요.",
        "실효성 있는 인사이트를 빨리 얻을 수 있는 흐름으로 정리해봤어요.",
    ]
    growth_openers = [
        "성장 의도가 분명해서 읽고 행동으로 이어지기 쉬운 책 위주로 골랐어요.",
        "배움의 밀도를 올릴 수 있는 책부터 먼저 배치했어요.",
        "한 단계 확장되는 느낌을 줄 수 있는 방향으로 추천 순서를 잡았어요.",
    ]
    neutral_openers = [
        "말씀해주신 포인트를 바탕으로 결이 잘 맞는 책부터 정리했어요.",
        "요청하신 맥락에 맞춰 과하게 무겁지 않으면서도 밀도 있는 책으로 추렸어요.",
        "입력해주신 상황을 기준으로 지금 읽기 좋은 우선순위로 묶어봤어요.",
    ]

    if any(word in lower for word in ["우울", "불안", "지치", "힘들", "외롭", "슬프", "번아웃"]):
        opener = pick(emotion_openers, 1)
    elif any(word in lower for word in ["사랑", "연애", "로맨스", "이별"]):
        opener = pick(love_openers, 2)
    elif any(word in lower for word in ["관계", "우정", "친구", "대인관계", "인간관계"]):
        opener = pick(
            [
                "사람 사이의 거리와 온도를 다루는 책이 필요한 상황으로 보여요.",
                "관계 주제는 현실 적용이 중요해서 공감과 실천 포인트가 있는 책으로 골랐어요.",
                "우정/대인관계 맥락에 맞춰 읽고 바로 써먹을 수 있는 결로 추렸어요.",
            ],
            12,
        )
    elif any(word in lower for word in ["일", "업무", "직장", "커리어", "성과"]):
        opener = pick(work_openers, 3)
    elif any(word in lower for word in ["성장", "배움", "공부", "자기계발", "목표"]):
        opener = pick(growth_openers, 4)
    else:
        opener = pick(neutral_openers, 5)

    ai_summary = RecommendationService.trim_text(base_message, limit=140)
    if ai_summary and "추천해드립니다" not in ai_summary and "추천을 제공합니다" not in ai_summary:
        context_line = ai_summary
    else:
        context_by_theme = {
            "healing": [
                "정서적 피로를 낮추면서 몰입할 수 있는 흐름으로 골랐어요.",
                "지금 감정 상태에서 부담이 덜한 톤의 책을 우선 배치했어요.",
            ],
            "work": [
                "실무 감각과 판단력에 도움이 되는 책을 먼저 올렸어요.",
                "업무 상황에 직접 연결되는 내용 중심으로 후보를 좁혔어요.",
            ],
            "growth": [
                "배움 밀도를 높일 수 있는 주제 흐름을 기준으로 정리했어요.",
                "장기적으로 시야를 넓히는 데 도움이 되는 축으로 추렸어요.",
            ],
            "goals": [
                "목표 실행에 옮기기 쉬운 책을 우선순위로 두었어요.",
                "동기보다 실행 유지에 도움이 되는 방향으로 골랐어요.",
            ],
        }
        context_line = pick(context_by_theme.get(first_theme, neutral_openers), 6)

    if len(titles) >= 2:
        book_line = (
            f"이번에는 '{titles[0]}'와 '{titles[1]}'처럼 지금 질문과 정서에 맞닿는 책들을 중심으로 골랐어요."
        )
    elif len(titles) == 1:
        book_line = f"이번 추천은 '{titles[0]}' 한 권에 집중했어요. 지금 질문과 가장 직접적으로 맞닿아 있기 때문이에요."
    else:
        book_line = "이번 추천은 지금 질문과 맞닿는 정서와 주제 결을 우선으로 좁혀서 골랐어요."

    return f"{opener} {context_line} {book_line}"


def _safe_load_list_json(raw: str) -> list:
    if not raw:
        return []
    try:
        loaded = json.loads(raw)
    except Exception:
        return []
    return loaded if isinstance(loaded, list) else []


def _to_consent_response(current_status_row) -> PersonalizationConsentStatusResponse:
    status = (current_status_row.consent_status or "pending").strip().lower()
    if status not in {"pending", "agreed", "declined"}:
        status = "pending"
    return PersonalizationConsentStatusResponse(
        success=True,
        status=status,  # type: ignore[arg-type]
        can_use_personalization=status == CONSENT_AGREED,
        consented_at=current_status_row.consented_at.isoformat() if current_status_row.consented_at else None,
        declined_at=current_status_row.declined_at.isoformat() if current_status_row.declined_at else None,
        updated_at=current_status_row.updated_at.isoformat() if current_status_row.updated_at else None,
    )


def _build_discussion_history_item(
    session_row: AIDiscussionSession,
    book_map: dict[int, Book],
) -> DiscussionHistoryItem:
    turns = _safe_load_list_json(session_row.conversation_history)
    last_turn = turns[-1] if turns else {}
    if not isinstance(last_turn, dict):
        last_turn = {}

    book = book_map.get(session_row.book_id)
    book_payload = None
    if book:
        book_payload = DiscussionHistoryBook(
            id=book.id,
            title=book.title or f"도서 #{book.id}",
            author=book.author or "저자 미상",
            publisher=book.publisher,
            cover_image=book.cover_image,
            description=book.description,
            price=book.price,
            rating=book.rating,
        )

    return DiscussionHistoryItem(
        discussion_id=session_row.discussion_id,
        book_id=session_row.book_id,
        topic=session_row.topic or "",
        turn_count=int(session_row.turn_count or 0),
        last_user_message=str(last_turn.get("user") or ""),
        last_assistant_message=str(last_turn.get("assistant") or ""),
        book=book_payload,
        created_at=session_row.created_at.isoformat() if session_row.created_at else None,
        updated_at=session_row.updated_at.isoformat() if session_row.updated_at else None,
    )


@router.get("/personalization-consent/me", response_model=PersonalizationConsentStatusResponse)
def get_personalization_consent_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = PersonalizationConsentService.get_or_create(db, current_user.id)
    return _to_consent_response(row)


@router.put("/personalization-consent", response_model=PersonalizationConsentStatusResponse)
def update_personalization_consent_status(
    request: PersonalizationConsentUpdateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        row = PersonalizationConsentService.update_status(
            db=db,
            user_id=current_user.id,
            status=request.status,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return _to_consent_response(row)


@router.post("/chat", response_model=RecommendationResponse)
def chat_recommendation(
    request: RecommendationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """AI 추천 채팅 (로그인 필수)"""

    can_use_personalization = PersonalizationConsentService.is_agreed(db, current_user.id)
    profile = PersonalizationService.get_profile(db, current_user.id) if can_use_personalization else None
    profile_summary = profile.profile_summary if profile else ""
    requested_book_count = _extract_requested_book_count(
        request.message,
        getattr(request, "book_count", None),
    )
    requested_axes = _extract_requested_axes(request.message)
    request_style_tags = _extract_request_style_tags(request.message)
    quality_first_request = bool(requested_axes or request_style_tags or ("취향" in str(request.message or "") and "맞" in str(request.message or "")))
    intent = RecommendationService.classify_user_intent(request.message)

    # 0) 추천 요청이 아닌 일반 대화는 챗봇 답변만 반환
    if intent != "recommend":
        recent_histories, _ = RecommendationService.get_user_histories(
            db=db,
            user=current_user,
            limit=3,
            offset=0,
        )
        recent_dialogue = "\n".join(
            [f"Q: {row.user_message}\nA: {row.ai_response}" for row in recent_histories]
        )

        followup_context_note = ""
        followup_books: list[Book] = []
        if intent == "followup":
            latest_reco_history = RecommendationService.get_latest_recommendation_history(
                db=db,
                user=current_user,
            )
            if latest_reco_history:
                latest_ids = RecommendationService.parse_recommended_book_ids(
                    latest_reco_history.recommended_book_ids
                )
                followup_books = _ordered_books_by_ids(db, latest_ids[:5])
                direct_followup_reply = _build_followup_direct_reply(
                    user_message=request.message,
                    books=followup_books,
                )
                if direct_followup_reply:
                    RecommendationService.save_history(
                        db=db,
                        user=current_user,
                        user_message=request.message,
                        ai_response=direct_followup_reply,
                        book_ids=[],
                        theme="chat",
                    )
                    return RecommendationResponse(
                        success=True,
                        message=direct_followup_reply,
                        books=[],
                        ai_provider="rule",
                        ai_model="followup-rule",
                        fallback_applied=False,
                        fallback_reason=None,
                    )
                followup_context_note = _build_followup_context_note(followup_books)

        chat_result = AIFeatureService.chat_with_user(
            user_message=request.message,
            profile_summary=profile_summary or "",
            recent_dialogue=recent_dialogue,
            context_note=followup_context_note,
        )

        fallback_applied = chat_result.get("provider") == "fallback"
        fallback_reason = chat_result.get("fallback_reason") if fallback_applied else None
        provider_attempts = chat_result.get("provider_attempts")
        if fallback_applied:
            logger.warning(
                "recommendations.chat fallback(chat-only) user_id=%s reason=%s attempts=%s",
                current_user.id,
                fallback_reason or "ai_response_unavailable",
                provider_attempts or "",
            )

        history_response = chat_result.get("reply") or "좋아요. 계속 이야기해볼까요?"
        if fallback_applied and fallback_reason:
            history_response = f"{history_response} [fallback_reason:{fallback_reason}]"

        saved_history = RecommendationService.save_history(
            db=db,
            user=current_user,
            user_message=request.message,
            ai_response=history_response,
            book_ids=[],
            theme="chat",
        )

        if fallback_applied:
            provider_attempts_text = provider_attempts if isinstance(provider_attempts, str) else (
                str(provider_attempts) if provider_attempts is not None else None
            )
            RecommendationService.save_failure_case(
                db=db,
                user=current_user,
                source_history_id=saved_history.id,
                stage="chat_only",
                failure_reason=fallback_reason or "ai_response_unavailable",
                provider_attempts=provider_attempts_text,
                ai_provider=chat_result.get("provider"),
                ai_model=chat_result.get("model"),
                user_message=request.message,
                ai_response=history_response,
                book_ids=[],
                theme="chat",
            )

        return RecommendationResponse(
            success=True,
            message=chat_result.get("reply") or "좋아요. 계속 이야기해볼까요?",
            books=[],
            ai_provider=chat_result.get("provider"),
            ai_model=chat_result.get("model"),
            fallback_applied=fallback_applied,
            fallback_reason=fallback_reason,
        )

    # 1) 최근 추천 이력 기반 중복 제거 + 기본 후보군 구성
    recent_excluded_ids = RecommendationService.get_recent_recommended_book_ids(
        db=db,
        user=current_user,
        history_limit=20,
        max_ids=120,
    )
    active_excluded_ids = [] if quality_first_request else recent_excluded_ids

    fallback_message, books, theme = RecommendationService.get_recommendations(
        db=db,
        message=request.message,
        limit=max(18, requested_book_count * 6),
        exclude_book_ids=active_excluded_ids,
    )

    preference_context = _extract_profile_preference_context(profile) if profile else None
    fit_detail_map: dict[int, dict] = {}

    if preference_context:
        priority_axes = set(preference_context.get("priority_axes", []) or [])
        lowered_message = str(request.message or "")
        if not requested_axes and "취향" in lowered_message and ("잘 맞" in lowered_message or "가장" in lowered_message):
            requested_axes = priority_axes
        if not request_style_tags:
            if "humanities" in priority_axes:
                request_style_tags.add("reflective")
            if "growth" in priority_axes:
                request_style_tags.add("growth_focus")
            if "healing" in priority_axes or "healing" in (preference_context.get("preferred_axes", set()) or set()):
                request_style_tags.add("gentle")
    alignment_floor = _request_alignment_floor(requested_axes, request_style_tags)

    if profile:
        candidate_limit = max(30, requested_book_count * 12)
        candidate_query = RecommendationService._apply_recent_popular_filter(db.query(Book))
        if active_excluded_ids:
            candidate_query = candidate_query.filter(~Book.id.in_(active_excluded_ids))
        recent_candidate_books = RecommendationService._order_recent_popular(candidate_query).limit(candidate_limit).all()

        if recent_candidate_books:
            ranked_rows: list[tuple[Book, dict]] = []
            for book in recent_candidate_books:
                scored = PersonalizationService.score_book_fit(profile, book)
                fit_detail_map[book.id] = scored
                ranked_rows.append((book, scored))

            ranked_rows.sort(
                key=lambda row: (
                    -_score_book_request_alignment(row[0], requested_axes, request_style_tags),
                    -_score_book_preference_axes(row[0], preference_context),
                    0 if _book_matches_requested_axes(row[0], requested_axes) else 1,
                    0 if _book_matches_hard_preferences(row[0], preference_context, float(row[1].get("fit_score", 0.0))) else 1,
                    1 if _book_hits_excluded_axis(row[0], preference_context) else 0,
                    -float(row[1].get("fit_score", 0.0)),
                    -int(getattr(row[0], "click_count", 0) or 0),
                    -int(getattr(row[0], "review_count", 0) or 0),
                    -float(getattr(row[0], "rating", 0.0) or 0.0),
                    -((getattr(row[0], "published_date", None) or datetime.min.date()).toordinal()),
                    -int(getattr(row[0], "id", 0) or 0),
                )
            )

            if requested_axes:
                requested_rows = [row for row in ranked_rows if _book_matches_requested_axes(row[0], requested_axes)]
                if requested_rows:
                    ranked_rows = requested_rows + [row for row in ranked_rows if row not in requested_rows]

            prioritized_rows = [
                row for row in ranked_rows
                if _book_matches_hard_preferences(row[0], preference_context, float(row[1].get("fit_score", 0.0)))
                and _book_matches_requested_axes(row[0], requested_axes)
                and not _book_hits_excluded_axis(row[0], preference_context)
                and _score_book_request_alignment(row[0], requested_axes, request_style_tags) >= alignment_floor
            ]
            secondary_rows = [
                row for row in ranked_rows
                if row not in prioritized_rows
                and _book_matches_requested_axes(row[0], requested_axes)
                and not _book_hits_excluded_axis(row[0], preference_context)
                and _score_book_request_alignment(row[0], requested_axes, request_style_tags) >= alignment_floor
            ]
            books = [book for book, _ in (prioritized_rows + secondary_rows)[: max(18, requested_book_count * 6)]]

    curated_books, curated_scores = _build_curated_recent_candidate_books(
        db,
        profile=profile,
        exclude_ids=set(active_excluded_ids),
        limit=max(24, requested_book_count * 8),
        preference_context=preference_context,
        requested_axes=requested_axes,
        style_tags=request_style_tags,
    )
    top_curated_alignment = (
        _score_book_request_alignment(curated_books[0], requested_axes, request_style_tags)
        if curated_books else -999
    )
    if (
        not curated_books
        or len(curated_books) < requested_book_count
        or top_curated_alignment < (alignment_floor + 25)
    ):
        relaxed_books, relaxed_scores = _build_curated_recent_candidate_books(
            db,
            profile=profile,
            exclude_ids=set(),
            limit=max(24, requested_book_count * 8),
            preference_context=preference_context,
            requested_axes=requested_axes,
            style_tags=request_style_tags,
        )
        if relaxed_books:
            curated_books = relaxed_books
            curated_scores = relaxed_scores
    if curated_books:
        books = curated_books
        fit_detail_map.update(curated_scores)

    if requested_axes:
        requested_axis_books = [book for book in books if _book_matches_requested_axes(book, requested_axes)]
        if requested_axis_books and len(requested_axis_books) >= requested_book_count:
            books = requested_axis_books
        else:
            supplemental_books, supplemental_scores = _fetch_recent_axis_books(
                db,
                requested_axes=requested_axes,
                profile=profile,
                exclude_ids=set(active_excluded_ids),
                limit=max(18, requested_book_count * 6),
                preference_context=preference_context,
                style_tags=request_style_tags,
            )
            if supplemental_books:
                merged_books: list[Book] = []
                seen_ids: set[int] = set()
                for book in requested_axis_books + supplemental_books:
                    if book.id in seen_ids:
                        continue
                    merged_books.append(book)
                    seen_ids.add(book.id)
                books = merged_books
                fit_detail_map.update(supplemental_scores)

    if len(books) < requested_book_count:
        recent_cutoff_date = _recent_bestseller_cutoff_date()
        existing_ids = [book.id for book in books]
        extra_query = db.query(Book).filter(
            Book.theme == theme,
            Book.published_date >= recent_cutoff_date,
            or_(Book.is_popular.is_(True), Book.click_count > 0),
        )
        if active_excluded_ids:
            extra_query = extra_query.filter(~Book.id.in_(active_excluded_ids))
        if existing_ids:
            extra_query = extra_query.filter(~Book.id.in_(existing_ids))
        extra_books = (
            extra_query.order_by(
                Book.is_popular.desc(),
                Book.click_count.desc(),
                Book.review_count.desc(),
                Book.rating.desc(),
                Book.published_date.desc(),
                Book.id.desc(),
            )
            .limit(requested_book_count - len(books))
            .all()
        )
        if len(extra_books) < (requested_book_count - len(books)):
            fallback_extra_query = db.query(Book).filter(
                Book.theme == theme,
                Book.published_date >= recent_cutoff_date,
                or_(Book.is_popular.is_(True), Book.click_count > 0),
            )
            if existing_ids:
                fallback_extra_query = fallback_extra_query.filter(~Book.id.in_(existing_ids))
            fallback_extra_books = (
                fallback_extra_query.order_by(
                    Book.is_popular.desc(),
                    Book.click_count.desc(),
                    Book.review_count.desc(),
                    Book.rating.desc(),
                    Book.published_date.desc(),
                    Book.id.desc(),
                )
                .limit((requested_book_count - len(books)) - len(extra_books))
                .all()
            )
            extra_books.extend(fallback_extra_books)
        books.extend(extra_books)

    # 2) 개인 성향 + 모델 라우팅 기반 AI 추천
    ai_result = AIFeatureService.recommend_books(
        message=(
            f"{request.message}\n"
            f"추가 지침: 최근 3개월 이내 인기도서/베스트셀러만 추천하고, 총 {requested_book_count}권만 골라줘. "
            "사용자 상위 취향 축과 직접 맞닿는 책을 우선하고, 취향과 무관한 축의 책은 제외해줘. "
            "각 추천 이유는 반드시 사용자의 독서 성향 근거를 중심으로 설명해줘."
        ),
        profile_summary=profile_summary or "",
        candidate_books=books,
        top_k=min(requested_book_count, len(books)),
    )

    selected_pool: list[Book] = []
    seen_selected_ids: set[int] = set()
    for book in (ai_result.get("books") or []) + books:
        if book.id in seen_selected_ids:
            continue
        selected_pool.append(book)
        seen_selected_ids.add(book.id)

    selected_books = selected_pool or books
    selected_books = _enforce_recent_popular_mix(selected_books, books, requested_book_count)
    selected_books = sorted(
        selected_books,
        key=lambda book: (
            -_score_book_request_alignment(book, requested_axes, request_style_tags),
            -_score_book_preference_axes(book, preference_context),
            -int(getattr(book, "click_count", 0) or 0),
            -int(getattr(book, "review_count", 0) or 0),
            -float(getattr(book, "rating", 0.0) or 0.0),
            -((getattr(book, "published_date", None) or datetime.min.date()).toordinal()),
            -int(getattr(book, "id", 0) or 0),
        ),
    )

    if profile and preference_context:
        aligned_books: list[Book] = []
        seen_ids: set[int] = set()

        for book in selected_books:
            scored = fit_detail_map.get(book.id) or PersonalizationService.score_book_fit(profile, book)
            fit_detail_map[book.id] = scored
            if _book_hits_excluded_axis(book, preference_context):
                continue
            if not _book_matches_requested_axes(book, requested_axes):
                continue
            if _score_book_request_alignment(book, requested_axes, request_style_tags) < alignment_floor:
                continue
            if _book_matches_hard_preferences(book, preference_context, float(scored.get("fit_score", 0.0))):
                aligned_books.append(book)
                seen_ids.add(book.id)

        for book in selected_books:
            if book.id in seen_ids:
                continue
            scored = fit_detail_map.get(book.id) or PersonalizationService.score_book_fit(profile, book)
            fit_detail_map[book.id] = scored
            if _book_hits_excluded_axis(book, preference_context):
                continue
            if not _book_matches_requested_axes(book, requested_axes):
                continue
            if _score_book_request_alignment(book, requested_axes, request_style_tags) < alignment_floor:
                continue
            aligned_books.append(book)
            seen_ids.add(book.id)
            if len(aligned_books) >= requested_book_count:
                break

        for book in books:
            if book.id in seen_ids:
                continue
            scored = fit_detail_map.get(book.id) or PersonalizationService.score_book_fit(profile, book)
            fit_detail_map[book.id] = scored
            if _book_hits_excluded_axis(book, preference_context):
                continue
            if not _book_matches_requested_axes(book, requested_axes):
                continue
            if _score_book_request_alignment(book, requested_axes, request_style_tags) < alignment_floor:
                continue
            aligned_books.append(book)
            seen_ids.add(book.id)
            if len(aligned_books) >= requested_book_count:
                break

        selected_books = aligned_books[:requested_book_count]

    if requested_axes:
        selected_books = [book for book in selected_books if _book_matches_requested_axes(book, requested_axes)]

    if len(selected_books) < requested_book_count:
        if requested_axes:
            supplemental_books, supplemental_scores = _fetch_recent_axis_books(
                db,
                requested_axes=requested_axes,
                profile=profile,
                exclude_ids={book.id for book in selected_books} | set(active_excluded_ids),
                limit=requested_book_count - len(selected_books),
                preference_context=preference_context,
                style_tags=request_style_tags,
            )
        else:
            supplemental_books, supplemental_scores = _fetch_recent_profile_aligned_books(
                db,
                profile=profile,
                exclude_ids={book.id for book in selected_books} | set(active_excluded_ids),
                limit=requested_book_count - len(selected_books),
                preference_context=preference_context,
                requested_axes=requested_axes,
                style_tags=request_style_tags,
            )
        fit_detail_map.update(supplemental_scores)
        for book in supplemental_books:
            if _score_book_request_alignment(book, requested_axes, request_style_tags) < alignment_floor:
                continue
            if book.id not in {existing.id for existing in selected_books}:
                selected_books.append(book)
            if len(selected_books) >= requested_book_count:
                break

    ai_message = ai_result.get("analysis") or fallback_message
    reason_map = ai_result.get("reasons") or {}
    fallback_applied = ai_result.get("provider") == "fallback"
    fallback_reason = ai_result.get("fallback_reason") if fallback_applied else None
    provider_attempts = ai_result.get("provider_attempts")

    if fallback_applied:
        fallback_reason = fallback_reason or "ai_response_unavailable"
        logger.warning(
            "recommendations.chat fallback user_id=%s reason=%s attempts=%s",
            current_user.id,
            fallback_reason,
            provider_attempts or "",
        )

    display_message = _build_conversational_recommendation_message(
        user_message=request.message,
        base_message=ai_message,
        selected_books=selected_books,
        fallback_applied=fallback_applied,
    )

    history_ai_response = display_message
    if fallback_applied and fallback_reason:
        history_ai_response = f"{display_message} [fallback_reason:{fallback_reason}]"

    # 히스토리 저장
    book_ids = [book.id for book in selected_books]
    saved_history = RecommendationService.save_history(
        db=db,
        user=current_user,
        user_message=request.message,
        ai_response=history_ai_response,
        book_ids=book_ids,
        theme=theme
    )

    if fallback_applied:
        provider_attempts_text = provider_attempts if isinstance(provider_attempts, str) else (
            str(provider_attempts) if provider_attempts is not None else None
        )
        RecommendationService.save_failure_case(
            db=db,
            user=current_user,
            source_history_id=saved_history.id,
            stage="recommend",
            failure_reason=fallback_reason or "ai_response_unavailable",
            provider_attempts=provider_attempts_text,
            ai_provider=ai_result.get("provider"),
            ai_model=ai_result.get("model"),
            user_message=request.message,
            ai_response=history_ai_response,
            book_ids=book_ids,
            theme=theme,
        )
    
    # 추천 이유 생성
    theme_reasons = {
        "work": "업무 효율과 성과 향상에 도움",
        "healing": "마음의 휴식과 위로 제공",
        "growth": "지적 성장과 통찰력 향상"
    }
    
    # 응답 데이터 생성
    recommended_books = [
        RecommendedBookResponse(
            id=book.id,
            title=book.title,
            author=book.author,
            cover_image=book.cover_image,
            description=book.description,
            price=book.price,
            rating=book.rating,
            theme=get_theme_label(book.theme),
            reason=(
                _build_personalized_recommend_reason(book, fit_detail_map.get(book.id), preference_context)
                if profile and preference_context
                else reason_map.get(book.id, theme_reasons.get(book.theme, "추천 도서"))
            )
        )
        for book in selected_books
    ]
    
    return RecommendationResponse(
        success=True,
        message=display_message,
        books=recommended_books,
        ai_provider=ai_result.get("provider"),
        ai_model=ai_result.get("model"),
        fallback_applied=fallback_applied,
        fallback_reason=fallback_reason,
    )


@router.get("/home/personalized-books", response_model=RecommendationResponse)
def get_home_personalized_books(
    limit: int = Query(default=4, ge=1, le=8),
    refresh: bool = Query(default=False, description="true면 캐시를 무시하고 AI 추천을 재생성합니다."),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """추천 페이지 상단 개인화 AI 추천 도서 조회."""
    can_use_personalization = PersonalizationConsentService.is_agreed(db, current_user.id)
    profile = PersonalizationService.get_profile(db, current_user.id) if can_use_personalization else None
    profile_summary = profile.profile_summary if profile else ""
    cache_key = _build_home_personalized_cache_key(current_user.id, limit, profile)
    if not refresh:
        # 빠른 첫 렌더를 위해 stale 캐시도 즉시 반환
        cached_response = _get_cached_home_personalized_response(cache_key, allow_stale=True)
        if cached_response is not None:
            return cached_response

    candidate_limit = max(24, limit * 8)
    recent_cutoff_date = _recent_bestseller_cutoff_date()
    if profile:
        serialized = PersonalizationService.serialize_profile(profile)
        preferred_themes = [
            str(item.get("name", "")).strip().lower()
            for item in serialized.get("preferred_themes", [])
            if isinstance(item, dict) and str(item.get("name", "")).strip()
        ][:3]

        candidate_query = db.query(Book).filter(Book.published_date >= recent_cutoff_date)
        if preferred_themes:
            candidate_query = candidate_query.filter(Book.theme.in_(preferred_themes))
        candidate_books = (
            candidate_query
            .order_by(
                Book.is_popular.desc(),
                Book.click_count.desc(),
                Book.review_count.desc(),
                Book.rating.desc(),
                Book.published_date.desc(),
                Book.id.desc(),
            )
            .limit(candidate_limit)
            .all()
        )
        if len(candidate_books) < max(12, limit * 4):
            existing_ids = {book.id for book in candidate_books}
            supplement_query = db.query(Book)
            if existing_ids:
                supplement_query = supplement_query.filter(~Book.id.in_(existing_ids))
            if preferred_themes:
                supplement_query = supplement_query.filter(Book.theme.in_(preferred_themes))
            supplements = (
                supplement_query
                .order_by(
                    Book.is_popular.desc(),
                    Book.click_count.desc(),
                    Book.review_count.desc(),
                    Book.rating.desc(),
                    Book.published_date.desc(),
                    Book.id.desc(),
                )
                .limit(max(12, limit * 4) - len(candidate_books))
                .all()
            )
            candidate_books.extend(supplements)
    else:
        candidate_books = (
            db.query(Book)
            .filter(Book.published_date >= recent_cutoff_date)
            .order_by(
                Book.is_popular.desc(),
                Book.click_count.desc(),
                Book.review_count.desc(),
                Book.rating.desc(),
                Book.published_date.desc(),
                Book.id.desc(),
            )
            .limit(candidate_limit)
            .all()
        )
        if len(candidate_books) < max(12, limit * 4):
            existing_ids = {book.id for book in candidate_books}
            supplement_query = db.query(Book)
            if existing_ids:
                supplement_query = supplement_query.filter(~Book.id.in_(existing_ids))
            supplements = (
                supplement_query
                .order_by(
                    Book.is_popular.desc(),
                    Book.click_count.desc(),
                    Book.review_count.desc(),
                    Book.rating.desc(),
                    Book.published_date.desc(),
                    Book.id.desc(),
                )
                .limit(max(12, limit * 4) - len(candidate_books))
                .all()
            )
            candidate_books.extend(supplements)

    # 최근 노출 도서와의 중복을 줄여 같은 책 반복 호출을 완화
    recent_ids = set(_get_recent_home_personalized_ids(cache_key))
    if recent_ids:
        non_recent_candidates = [book for book in candidate_books if book.id not in recent_ids]
        if len(non_recent_candidates) >= max(limit * 2, 8):
            candidate_books = non_recent_candidates + [book for book in candidate_books if book.id in recent_ids]

    if not candidate_books:
        return RecommendationResponse(
            success=True,
            message="추천 가능한 도서 데이터가 아직 충분하지 않습니다.",
            books=[],
            ai_provider="fallback",
            ai_model="rule-based",
            fallback_applied=True,
            fallback_reason="no_candidate_books",
        )

    fit_score_map: dict[int, float] = {}
    fit_reason_map: dict[int, str] = {}
    if profile:
        scored_candidates = []
        for book in candidate_books:
            scored = PersonalizationService.score_book_fit(profile, book)
            scored_candidates.append((book, float(scored.get("fit_score", 0.0)), str(scored.get("fit_reason", "")).strip()))
        scored_candidates.sort(key=lambda row: row[1], reverse=True)
        narrowed = scored_candidates[: max(limit * 4, 16)]
        candidate_books = [row[0] for row in narrowed]
        fit_score_map = {book.id: score for book, score, _ in narrowed}
        fit_reason_map = {book.id: reason for book, _, reason in narrowed if reason}

    ai_message_seed = (
        "추천 페이지 상단 개인화 영역에 노출할 도서를 고르는 요청입니다. "
        "사용자 독서 성향에 맞는 책을 우선하되, 최근 3개월 이내 인기도서/베스트셀러를 강하게 우선해 선별해줘. "
        "가능하면 결과의 과반은 최신 인기 도서로 구성하고, 오래된 책만 반복해서 추천하지 마."
    )
    ai_result = AIFeatureService.recommend_books(
        message=ai_message_seed,
        profile_summary=profile_summary or "독서 성향 데이터 없음",
        candidate_books=candidate_books,
        top_k=limit,
    )
    selected_books = list(ai_result.get("books") or [])

    if len(selected_books) < limit:
        used_ids = {book.id for book in selected_books}
        for book in candidate_books:
            if book.id in used_ids:
                continue
            selected_books.append(book)
            used_ids.add(book.id)
            if len(selected_books) >= limit:
                break

    selected_books = selected_books[:limit]
    selected_books = _enforce_recent_popular_mix(selected_books, candidate_books, limit)

    # AI 결과가 최근 추천과 지나치게 겹치면 비중복 도서로 보정(토큰 추가 사용 없음)
    if recent_ids and selected_books:
        overlap_ratio = sum(1 for book in selected_books if book.id in recent_ids) / max(len(selected_books), 1)
        if overlap_ratio >= 0.75:
            rotated: list[Book] = [book for book in selected_books if book.id not in recent_ids]
            used_ids = {book.id for book in rotated}
            for book in candidate_books:
                if book.id in used_ids or book.id in recent_ids:
                    continue
                rotated.append(book)
                used_ids.add(book.id)
                if len(rotated) >= limit:
                    break
            if len(rotated) >= limit:
                selected_books = rotated[:limit]

    _set_recent_home_personalized_ids(cache_key, [book.id for book in selected_books])
    reason_map = ai_result.get("reasons") or {}
    fallback_applied = ai_result.get("provider") == "fallback"
    fallback_reason = ai_result.get("fallback_reason") if fallback_applied else None

    response_message = ""

    recommended_books = [
        RecommendedBookResponse(
            id=book.id,
            title=book.title,
            author=(book.author or "").replace("^", ", "),
            cover_image=book.cover_image,
            description=book.description,
            price=book.price,
            rating=float(book.rating or 0.0),
            theme=get_theme_label(book.theme or "growth"),
            reason=str(
                reason_map.get(book.id)
                or fit_reason_map.get(book.id)
                or "사용자 성향과 도서 데이터 기반으로 추천했습니다."
            ),
            match_score=round(float(fit_score_map.get(book.id, 0.0)), 1) if profile else None,
        )
        for book in selected_books
    ]

    response_payload = RecommendationResponse(
        success=True,
        message=response_message,
        books=recommended_books,
        ai_provider=ai_result.get("provider"),
        ai_model=ai_result.get("model"),
        fallback_applied=fallback_applied,
        fallback_reason=fallback_reason,
    )
    _set_cached_home_personalized_response(cache_key, response_payload)
    return response_payload


@router.get("/history", response_model=RecommendationHistoryListResponse)
def get_recommendation_history(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """추천 히스토리 조회 (로그인 필수)"""
    
    histories, total = RecommendationService.get_user_histories(
        db=db,
        user=current_user,
        limit=limit,
        offset=offset
    )
    
    return RecommendationHistoryListResponse(
        success=True,
        total=total,
        data=histories
    )


@router.get("/history/{history_id}")
def get_recommendation_history_detail(
    history_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """특정 추천 히스토리 상세 조회 (로그인 필수)"""
    
    history = RecommendationService.get_history_by_id(
        db=db,
        user=current_user,
        history_id=history_id
    )
    
    if not history:
        raise HTTPException(
            status_code=404,
            detail="History not found"
        )
    
    # 추천된 도서 조회
    book_ids = [int(id) for id in history.recommended_book_ids.split(",") if id]
    books = db.query(Book).filter(Book.id.in_(book_ids)).all() if book_ids else []
    
    return {
        "success": True,
        "data": {
            "id": history.id,
            "user_message": history.user_message,
            "ai_response": history.ai_response,
            "theme": get_theme_label(history.theme),
            "theme_code": history.theme,
            "created_at": history.created_at,
            "books": [
                {
                    "id": book.id,
                    "title": book.title,
                    "author": book.author,
                    "cover_image": book.cover_image,
                    "price": book.price,
                    "rating": book.rating
                }
                for book in books
            ]
        }
    }


@router.delete("/history/{history_id}")
def delete_recommendation_history(
    history_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """특정 추천 히스토리 삭제 (로그인 필수)"""

    deleted = RecommendationService.delete_history_by_id(
        db=db,
        user=current_user,
        history_id=history_id
    )

    if not deleted:
        raise HTTPException(
            status_code=404,
            detail="History not found"
        )

    return {
        "success": True,
        "message": "History deleted successfully",
        "history_id": history_id
    }


@router.post("/taste-profile/analyze", response_model=TasteProfileAnalyzeResponse)
def analyze_taste_profile(
    request: TasteProfileAnalyzeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """사용자 독서 성향 분석 및 저장"""
    PersonalizationConsentService.ensure_agreed(db, current_user.id)
    try:
        profile, missing_ids = PersonalizationService.analyze_and_save_profile(
            db=db,
            user=current_user,
            favorite_book_ids=request.favorite_book_ids,
            avoided_book_ids=request.avoided_book_ids,
            include_behavior_signals=request.include_behavior_signals,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    profile_data = TasteProfileData.model_validate(
        PersonalizationService.serialize_profile(profile)
    )

    return TasteProfileAnalyzeResponse(
        success=True,
        message="독서 성향 분석이 완료되었습니다.",
        profile=profile_data,
        missing_book_ids=missing_ids,
    )


@router.get("/taste-profile/me", response_model=TasteProfileData)
def get_my_taste_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """현재 사용자 독서 성향 프로파일 조회"""
    PersonalizationConsentService.ensure_agreed(db, current_user.id)
    profile = PersonalizationService.get_profile(db, current_user.id)
    if not profile:
        raise HTTPException(
            status_code=404,
            detail="Taste profile not found. Analyze profile first."
        )
    return TasteProfileData.model_validate(PersonalizationService.serialize_profile(profile))


@router.post("/compare/personalized", response_model=PersonalizedCompareResponse)
def compare_books_personalized(
    request: PersonalizedCompareRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """사용자 성향 기반 도서 비교"""
    PersonalizationConsentService.ensure_agreed(db, current_user.id)
    try:
        result = PersonalizationService.compare_books_for_user(
            db=db,
            user=current_user,
            book_ids=request.book_ids,
        )
    except ValueError as exc:
        message = str(exc)
        if "not found" in message.lower():
            raise HTTPException(status_code=404, detail=message)
        raise HTTPException(status_code=400, detail=message)

    profile = PersonalizationService.get_profile(db, current_user.id)
    profile_summary = profile.profile_summary if profile else ""

    raw_books = db.query(Book).filter(Book.id.in_(request.book_ids)).all()
    raw_book_map = {book.id: book for book in raw_books}
    ordered_books = [raw_book_map[book_id] for book_id in request.book_ids if book_id in raw_book_map]

    base_scores = {item["id"]: float(item["fit_score"]) for item in result["books"]}
    ai_compare = AIFeatureService.compare_books(
        profile_summary=profile_summary,
        books=ordered_books,
        base_fit_scores=base_scores,
    )

    insight_map = ai_compare.get("insights", {})

    if result["books"]:
        recommended_book_id = max(
            result["books"],
            key=lambda item: (
                float((insight_map.get(item["id"]) or {}).get("blended_fit_score") or item.get("fit_score") or 0.0),
                float((insight_map.get(item["id"]) or {}).get("ai_fit_score") or 0.0),
                float(item.get("fit_score") or 0.0),
            ),
        )["id"]
    else:
        recommended_book_id = result["recommended_book_id"]

    merged_books = []
    used_ai_comments: set[str] = set()
    for book_result in result["books"]:
        payload = dict(book_result)
        insight = insight_map.get(payload["id"]) or {}
        payload["ai_fit_score"] = insight.get("ai_fit_score")
        payload["blended_fit_score"] = insight.get("blended_fit_score")
        payload["ai_pros"] = insight.get("pros", [])
        payload["ai_cons"] = insight.get("cons", [])
        payload["ai_comment"] = _build_personalized_compare_comment(
            fit_score=float(payload.get("fit_score") or 0.0),
            blended_fit_score=float(payload.get("blended_fit_score")) if payload.get("blended_fit_score") is not None else None,
            fit_reason=payload.get("fit_reason") or "",
            ai_pros=payload.get("ai_pros") or [],
            ai_cons=payload.get("ai_cons") or [],
            is_recommended=(payload.get("id") == recommended_book_id),
        )
        payload["ai_comment"] = _make_unique_compare_comment(
            payload["ai_comment"],
            used_ai_comments,
            is_recommended=(payload.get("id") == recommended_book_id),
            fit_score=float(payload.get("fit_score") or 0.0),
            blended_fit_score=float(payload.get("blended_fit_score")) if payload.get("blended_fit_score") is not None else None,
        )
        used_ai_comments.add(payload["ai_comment"])
        merged_books.append(payload)

    merged_books.sort(
        key=lambda item: float(item.get("blended_fit_score") or item.get("fit_score") or 0.0),
        reverse=True,
    )
    if merged_books:
        recommended_book_id = int(merged_books[0]["id"])
    books = [PersonalizedBookFit.model_validate(book_result) for book_result in merged_books]

    winner_payload = next((item for item in merged_books if int(item["id"]) == recommended_book_id), None)
    recommended_reason = _build_personalized_compare_summary(winner_payload) if winner_payload else result["recommended_reason"]

    return PersonalizedCompareResponse(
        success=True,
        recommended_book_id=recommended_book_id,
        recommended_reason=recommended_reason,
        books=books,
        not_found_ids=result["not_found_ids"],
        ai_summary=recommended_reason,
        ai_provider=ai_compare.get("provider"),
        ai_model=ai_compare.get("model"),
    )


@router.get("/discuss/history", response_model=DiscussionHistoryListResponse)
def get_discussion_histories(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    rows = (
        db.query(AIDiscussionSession)
        .filter(AIDiscussionSession.user_id == current_user.id)
        .order_by(AIDiscussionSession.updated_at.desc(), AIDiscussionSession.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    total = (
        db.query(AIDiscussionSession)
        .filter(AIDiscussionSession.user_id == current_user.id)
        .count()
    )

    book_ids = list({row.book_id for row in rows if row.book_id})
    books = db.query(Book).filter(Book.id.in_(book_ids)).all() if book_ids else []
    book_map = {book.id: book for book in books}

    data = [_build_discussion_history_item(row, book_map) for row in rows]
    return DiscussionHistoryListResponse(success=True, total=total, data=data)


@router.get("/discuss/history/{discussion_id}", response_model=DiscussionHistoryDetailResponse)
def get_discussion_history_detail(
    discussion_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = (
        db.query(AIDiscussionSession)
        .filter(
            AIDiscussionSession.discussion_id == discussion_id,
            AIDiscussionSession.user_id == current_user.id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Discussion history not found")

    book = db.query(Book).filter(Book.id == row.book_id).first()
    book_map = {book.id: book} if book else {}
    item = _build_discussion_history_item(row, book_map)

    history_rows = _safe_load_list_json(row.conversation_history)
    turns: list[DiscussionHistoryTurn] = []
    for turn in history_rows:
        if not isinstance(turn, dict):
            continue
        turns.append(
            DiscussionHistoryTurn(
                user=str(turn.get("user") or ""),
                assistant=str(turn.get("assistant") or ""),
                provider=str(turn.get("provider") or "") or None,
                model=str(turn.get("model") or "") or None,
                created_at=str(turn.get("created_at") or "") or None,
            )
        )

    return DiscussionHistoryDetailResponse(
        success=True,
        data=item,
        conversation_history=turns,
    )


@router.delete("/discuss/history/{discussion_id}")
def delete_discussion_history(
    discussion_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    row = (
        db.query(AIDiscussionSession)
        .filter(
            AIDiscussionSession.discussion_id == discussion_id,
            AIDiscussionSession.user_id == current_user.id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Discussion history not found")

    db.delete(row)
    db.commit()

    return {
        "success": True,
        "message": "Discussion history deleted successfully",
        "discussion_id": discussion_id,
    }


@router.post("/discuss/book", response_model=BookDiscussionResponse)
def discuss_book(
    request: BookDiscussionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """도서 문맥 기반 AI 토론.

    - 세션 시작: discussion_id 없이 호출 -> 세션 생성
    - 세션 이어가기: discussion_id와 함께 호출 -> 저장된 컨텍스트 재사용
    - 각 턴마다 include_web_context=true면 Anthropic Web Search를 모델이 필요 시 자동 사용
    """
    user_id = current_user.id

    if request.discussion_id:
        try:
            discuss_result = AIFeatureService.continue_discussion_session(
                db=db,
                discussion_id=request.discussion_id,
                user_id=user_id,
                user_message=request.user_message,
                topic=request.topic,
                include_web_context=request.include_web_context,
            )
        except ValueError:
            raise HTTPException(status_code=404, detail="Discussion session not found")

        return BookDiscussionResponse(
            success=True,
            discussion_id=str(discuss_result["discussion_id"]),
            stance=discuss_result["stance"],
            answer=discuss_result["answer"],
            references=discuss_result.get("references", []),
            context_sources=discuss_result.get("context_sources", []),
            context_chunk_count=int(discuss_result.get("context_chunk_count", 0)),
            used_cached_context=bool(discuss_result.get("used_cached_context", True)),
            web_search_used=bool(discuss_result.get("web_search_used", False)),
            web_search_reference_count=int(discuss_result.get("web_search_reference_count", 0)),
            ai_provider=discuss_result.get("provider"),
            ai_model=discuss_result.get("model"),
            persona_id=discuss_result.get("persona_id"),
            persona_name=discuss_result.get("persona_name"),
        )

    if not request.book_id:
        raise HTTPException(status_code=400, detail="book_id is required when starting a discussion")
    if not request.topic:
        raise HTTPException(status_code=400, detail="topic is required when starting a discussion")

    book = db.query(Book).filter(Book.id == request.book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="Book not found")

    discuss_result = AIFeatureService.start_discussion_session(
        db=db,
        user_id=user_id,
        book=book,
        topic=request.topic,
        first_user_message=request.user_message,
        include_web_context=request.include_web_context,
        max_chunks=request.max_context_chunks,
    )

    return BookDiscussionResponse(
        success=True,
        discussion_id=str(discuss_result["discussion_id"]),
        stance=discuss_result["stance"],
        answer=discuss_result["answer"],
        references=discuss_result.get("references", []),
        context_sources=discuss_result.get("context_sources", []),
        context_chunk_count=int(discuss_result.get("context_chunk_count", 0)),
        used_cached_context=bool(discuss_result.get("used_cached_context", False)),
        web_search_used=bool(discuss_result.get("web_search_used", False)),
        web_search_reference_count=int(discuss_result.get("web_search_reference_count", 0)),
        ai_provider=discuss_result.get("provider"),
        ai_model=discuss_result.get("model"),
        persona_id=discuss_result.get("persona_id"),
        persona_name=discuss_result.get("persona_name"),
    )


@router.get("/ai-routing")
def get_ai_routing():
    """기능별 모델 라우팅 상태 조회"""
    return {
        "success": True,
        "routing": AIFeatureService.get_routing_config(),
    }
