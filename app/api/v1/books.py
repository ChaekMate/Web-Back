"""
도서 API 엔드포인트
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import func, or_, desc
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
from app.services.personalization_service import PersonalizationService
from app.services.personalization_consent_service import PersonalizationConsentService
from app.schemas.compare import BookCompareRequest
from datetime import datetime, timedelta, date
import re
import json
import random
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
CURATOR_PICK_CACHE_HOURS = 6
CURATOR_PICK_MIN_CANDIDATE_SIZE = 48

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
    "novel": ["소설", "한국소설", "외국소설", "추리/미스터리", "SF/판타지", "로맨스"],
    "humanities": ["인문", "철학", "심리학", "언어학", "교육학", "역사", "사회과학", "정치", "사회학", "법학", "종교"],
    "economics": ["경제경영", "경제", "경영", "마케팅", "재테크", "자기계발", "성공/처세", "인간관계", "시간관리"],
    "self-improvement": ["자기계발", "성공/처세", "인간관계", "시간관리"],
    "science": ["과학", "기술공학", "물리학", "화학", "생물학", "천문학", "컴퓨터", "프로그래밍", "IT"],
    "art": ["예술", "미술", "음악", "영화", "디자인"],
    "essay": ["에세이"],
    "children": ["어린이", "아동"],
}

BESTSELLER_CATEGORY_RULES = {
    "novel": {
        "codes": ["novel"],
        "names": ["소설", "한국소설", "외국소설", "추리/미스터리", "SF/판타지", "로맨스", "시/희곡", "소설/시/희곡"],
    },
    "essay": {
        "codes": ["essay"],
        "names": ["에세이"],
    },
    "humanities": {
        "codes": ["humanities"],
        "names": ["인문", "철학", "심리학", "언어학", "교육학", "역사", "사회과학", "정치", "사회학", "법학", "종교", "인문/사회/역사"],
    },
    "economics": {
        "codes": ["economics", "economy", "business", "management"],
        "names": ["경제경영", "경제/경영", "경제", "경영", "마케팅", "재테크"],
    },
    "self-improvement": {
        "codes": ["self-improvement", "selfhelp"],
        "names": ["자기계발", "성공/처세", "인간관계", "시간관리"],
    },
    "science": {
        "codes": ["science", "computer", "it", "technology"],
        "names": ["과학", "기술공학", "물리학", "화학", "생물학", "천문학", "컴퓨터", "프로그래밍", "IT", "과학/기술"],
    },
    "art": {
        "codes": ["art"],
        "names": ["예술", "미술", "음악", "영화", "디자인"],
    },
    "children": {
        "codes": ["children"],
        "names": ["어린이", "아동"],
    },
}


def _build_curator_cache_key(limit: int) -> str:
    return f"curator_picks:limit:{limit}"


def _normalize_cover_image_url(url: str | None) -> str:
    value = (url or "").strip()
    if not value:
        return DEFAULT_IMAGE

    cover_overrides = {
        "https://shopping-phinf.pstatic.net/main_4650611/46506112620.20240321071007.jpg": "https://image.yes24.com/goods/125557465/XL",
    }

    if value in cover_overrides:
        return cover_overrides[value]

    if value.startswith("http://"):
        value = "https://" + value[len("http://"):]

    if "?type=m1" in value:
        value = value.replace("?type=m1", "")

    if "/cover200/" in value:
        value = value.replace("/cover200/", "/cover500/")

    if value.endswith("-S.jpg"):
        value = value[:-6] + "-L.jpg"

    return value or DEFAULT_IMAGE


def _serialize_curator_book(book: Book) -> dict:
    theme_code = book.theme
    category_code = book.category
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else UNKNOWN_AUTHOR,
        "publisher": (book.publisher or "").replace("^", ", "),
        "price": book.price,
        "cover_image": _normalize_cover_image_url(book.cover_image),
        "theme": get_theme_label(theme_code),
        "theme_code": theme_code,
        "category": get_category_label(category_code),
        "category_code": category_code,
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

    response_data: List[dict] = []
    for book_data, curator_rec in zip(books_data, curator_recommendations):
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
    theme_code = book.theme
    category_code = book.category
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else UNKNOWN_AUTHOR,
        "publisher": book.publisher.replace("^", ", ") if book.publisher else "",
        "isbn": book.isbn,
        "cover_image": _normalize_cover_image_url(book.cover_image),
        "price": book.price,
        "rating": book.rating,
        "theme": get_theme_label(theme_code),
        "theme_code": theme_code,
        "category": get_category_label(category_code),
        "category_code": category_code,
    }


def serialize_book(book: Book) -> dict:
    """Book 모델을 전체 형태로 변환 (상세 페이지용)"""
    recommendation_comment = build_recommendation_comment(book)
    theme_code = book.theme
    category_code = book.category
    return {
        "id": book.id,
        "title": book.title,
        "author": book.author.replace("^", ", ") if book.author else UNKNOWN_AUTHOR,
        "publisher": book.publisher.replace("^", ", ") if book.publisher else "",
        "isbn": book.isbn,
        "cover_image": _normalize_cover_image_url(book.cover_image),
        "description": book.description,
        "price": book.price,
        "rating": book.rating,
        "theme": get_theme_label(theme_code),
        "theme_code": theme_code,
        "category": get_category_label(category_code),
        "category_code": category_code,
        "published_date": str(book.published_date) if book.published_date else None,
        "page_count": book.page_count,
        "recommendation_comment": recommendation_comment,
        "recommendation_comment_is_generated": True,
        "overview": build_book_overview(book),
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


BOOK_THEME_LABELS = {
    "work": "일과 커리어",
    "healing": "힐링",
    "growth": "성장",
    "goals": "목표 달성",
    "chat": "대화",
}

BOOK_CATEGORY_LABELS = {
    "novel": "소설",
    "소설": "소설",
    "humanities": "인문",
    "인문": "인문",
    "economics": "경제/경영",
    "경제경영": "경제/경영",
    "science": "과학",
    "과학": "과학",
    "art": "예술",
    "예술": "예술",
    "essay": "에세이",
    "에세이": "에세이",
    "self-improvement": "자기계발",
    "자기계발": "자기계발",
    "philosophy": "철학",
    "철학": "철학",
    "technology": "기술",
    "기술공학": "기술/공학",
    "fiction": "소설",
    "business": "경제/경영",
    "management": "경제/경영",
    "science-fiction": "과학",
    "children": "어린이",
    "comic": "만화",
    "history": "역사",
    "역사": "역사",
    "social": "사회",
    "사회과학": "사회과학",
    "sociology": "사회학",
    "psychology": "심리학",
    "computer": "컴퓨터",
    "it": "기술",
    "economy": "경제/경영",
    "종교": "종교",
}

BOOK_DOMAIN_TEXT_LABELS = {
    **BOOK_THEME_LABELS,
    **BOOK_CATEGORY_LABELS,
    "book": "도서",
    "books": "도서",
    "reader": "독자",
    "readers": "독자",
    "reading": "독서",
    "theme": "주제",
    "themes": "주제",
    "category": "카테고리",
    "categories": "카테고리",
    "taste": "취향",
    "profile": "성향",
    "match": "적합도",
    "high": "높음",
    "medium": "중간",
    "low": "낮음",
}


def normalize_text(text: Optional[str]) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def localize_domain_text(text: Optional[str]) -> str:
    localized = normalize_text(text)
    if not localized:
        return ""

    replacements = sorted(BOOK_DOMAIN_TEXT_LABELS.items(), key=lambda item: len(item[0]), reverse=True)
    for source, target in replacements:
        pattern = rf"\b{re.escape(source)}\b"
        localized = re.sub(pattern, target, localized, flags=re.IGNORECASE)
    return localized


def ensure_sentence_completion(text: str) -> str:
    cleaned = localize_domain_text(text).strip(" ,;:")
    if not cleaned:
        return ""
    cleaned = re.sub(r"(?:\.\.\.|…)+$", "", cleaned).strip()
    if cleaned.endswith(("다", "요", "죠", "니다", "습니다", "입니다", "해요", "돼요", "네요")):
        return f"{cleaned}."
    if cleaned[-1] not in ".!?":
        return f"{cleaned}."
    return cleaned


def extract_complete_description_sentences(description: Optional[str], limit: int = 2) -> List[str]:
    cleaned = localize_domain_text(description)
    if not cleaned:
        return []
    cleaned = re.sub(r"(?:\.\.\.|…)+", ". ", cleaned)
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    sentences: List[str] = []
    for part in parts:
        sentence = ensure_sentence_completion(part)
        if not sentence:
            continue
        if len(sentence) < 18:
            continue
        if "AI" in sentence or "메타데이터" in sentence:
            continue
        sentences.append(sentence)
        if len(sentences) >= limit:
            break
    return sentences


def get_theme_label(theme: Optional[str]) -> str:
    key = normalize_text(theme).lower()
    return BOOK_THEME_LABELS.get(key, localize_domain_text(theme) or "독서")


def get_category_label(category: Optional[str]) -> str:
    key = normalize_text(category).lower()
    return BOOK_CATEGORY_LABELS.get(key, localize_domain_text(category) or "도서")


def build_reader_sentence(book: Book, theme_label: str, category_label: str) -> str:
    theme_key = normalize_text(book.theme).lower()
    if theme_key == "work":
        return "일과 커리어를 더 선명하게 정리하고 싶은 독자에게 특히 잘 맞습니다."
    if theme_key == "healing":
        return "마음을 조금 가라앉히고 차분한 호흡으로 읽을 책을 찾는 독자에게 어울립니다."
    if theme_key == "growth":
        return "생각의 폭을 넓히거나 익숙한 관점을 다시 점검해보고 싶은 독자에게 추천할 만합니다."
    if theme_key == "goals":
        return "실행력과 생활 리듬을 다듬고 싶은 독자에게 부담 없이 권할 수 있습니다."
    return f"{theme_label} 흐름이나 {category_label} 계열 책에 관심 있는 독자라면 자연스럽게 읽어갈 수 있습니다."


def build_focus_sentence(book: Book, theme_label: str, category_label: str) -> str:
    title = normalize_text(book.title) or "이 책"
    return f"{title}은 {theme_label} 흐름 안에서 {category_label} 독서의 매력을 또렷하게 전해주는 책입니다."


def build_point_sentence(book: Book) -> str:
    if book.published_date:
        return "핵심 장면과 메시지를 천천히 따라가다 보면 지금의 고민과 연결되는 지점을 자연스럽게 발견할 수 있습니다."
    return "처음부터 많은 배경지식을 요구하기보다, 한 가지 포인트씩 따라가며 읽는 재미를 만들어주는 편입니다."


def build_mood_sentence(book: Book, theme_label: str, category_label: str) -> str:
    theme_key = normalize_text(book.theme).lower()
    if theme_key == "work":
        return "실용적인 감각이 살아 있으면서도 지나치게 딱딱하지 않아, 현실적인 문제의식을 차분하게 정리해 나가기 좋습니다."
    if theme_key == "healing":
        return "전체적으로 감정의 결을 세심하게 따라가는 편이라, 서두르지 않고 천천히 몰입하고 싶은 날에 특히 잘 어울립니다."
    if theme_key == "growth":
        return "생각을 한 번 더 확장하게 만드는 밀도가 있으면서도, 부담스럽게 어렵기보다 차분히 곱씹게 만드는 분위기를 지녔습니다."
    if theme_key == "goals":
        return "막연한 의욕을 자극하기보다 실제 생활에 연결될 만한 감각으로 내용을 정리해 주는 흐름이 강점입니다."
    return f"{category_label}의 재미를 유지하면서도 {theme_label} 흐름을 또렷하게 느낄 수 있어, 읽는 동안 책의 방향이 비교적 선명하게 잡히는 편입니다."


def build_closing_sentence(book: Book, theme_label: str, category_label: str) -> str:
    return f"{theme_label} 주제에 자연스럽게 스며들고 싶거나 {category_label} 계열 책을 너무 무겁지 않게 시작해보고 싶은 독자라면 만족도가 높을 가능성이 큽니다."


def extract_analysis_keywords(description: Optional[str], limit: int = 2) -> List[str]:
    cleaned = localize_domain_text(description)
    if not cleaned:
        return []

    candidates = re.findall(r"[가-힣A-Za-z]{2,}", cleaned)
    stopwords = {
        "그리고", "하지만", "그러나", "이야기", "내용", "독자", "작가", "저자",
        "책", "이", "그", "저", "정말", "매우", "가장", "대한", "통해", "위한",
        "있는", "없는", "하게", "하며", "에서", "으로", "까지", "처럼", "대한",
        "흐름", "주제", "분위기", "추천", "포인트",
    }
    keywords: List[str] = []
    for token in candidates:
        normalized = token.strip()
        if len(normalized) < 2:
            continue
        if normalized in stopwords:
            continue
        if normalized.lower() in BOOK_DOMAIN_TEXT_LABELS:
            continue
        if normalized in keywords:
            continue
        keywords.append(normalized)
        if len(keywords) >= limit:
            break
    return keywords


def build_overview_topic(book: Book, theme_label: str, category_label: str) -> str:
    keywords = extract_analysis_keywords(book.description, limit=2)
    if keywords:
        keyword_text = ", ".join(keywords)
        return f"{book.title}은 {keyword_text} 같은 문제의식을 중심에 두고 {theme_label} 흐름을 풀어가는 책으로 읽힙니다."
    return f"{book.title}은 {theme_label} 흐름 안에서 {category_label} 독서가 줄 수 있는 핵심 질문을 비교적 또렷하게 붙잡는 편입니다."


def build_overview_mood(book: Book, theme_label: str, category_label: str) -> str:
    rating = float(book.rating or 0.0)
    if rating >= 4.5:
        return f"완성도가 안정적으로 느껴지는 편이라 {category_label} 장르에 익숙하지 않은 독자도 비교적 편안하게 진입할 수 있습니다."
    if rating >= 4.0:
        return f"무겁게 밀어붙이기보다 흐름을 차분히 따라가게 만드는 결이 있어 {theme_label} 주제를 부담 없이 접하기 좋습니다."
    return f"강한 자극보다는 차분한 호흡으로 읽히는 편이라, 책의 분위기를 천천히 따라가고 싶은 독자에게 잘 맞습니다."


def build_overview_reader(book: Book, theme_label: str, category_label: str) -> str:
    theme_key = normalize_text(book.theme).lower()
    if theme_key == "work":
        return "일과 커리어를 정리하거나 실무 감각을 넓히고 싶은 독자라면 특히 공감할 지점이 많습니다."
    if theme_key == "healing":
        return "감정을 정돈하고 싶거나 너무 무겁지 않은 위로의 결을 찾는 독자에게 어울립니다."
    if theme_key == "growth":
        return "생각의 폭을 넓히고 익숙한 관점을 다시 점검해보고 싶은 독자에게 잘 맞습니다."
    if theme_key == "goals":
        return "생활 리듬이나 실행력을 조금 더 또렷하게 만들고 싶은 독자에게 권하기 좋은 편입니다."
    return f"{category_label} 계열 책을 처음 읽는 독자부터 {theme_label} 주제를 꾸준히 읽어온 독자까지 폭넓게 살펴볼 만합니다."


def build_overview_point(book: Book, theme_label: str, category_label: str) -> str:
    if book.page_count and book.page_count >= 350:
        return "짧게 핵심만 소비하기보다 여러 장면과 맥락을 따라가며 천천히 읽을수록 이 책의 장점이 더 살아나는 편입니다."
    if book.published_date:
        return "최근의 감각으로 다시 읽히는 지점을 살펴보면, 지금의 고민과 연결되는 포인트를 생각보다 쉽게 찾을 수 있습니다."
    return f"{theme_label} 주제를 너무 어렵지 않게 풀어내는 부분과 {category_label} 특유의 재미를 함께 보는 것이 핵심 포인트입니다."


def build_recommendation_comment(book: Book) -> str:
    theme_label = get_theme_label(book.theme)
    category_label = get_category_label(book.category)
    description_sentences = extract_complete_description_sentences(book.description, limit=3)

    sentences: List[str] = [
        build_focus_sentence(book, theme_label, category_label),
        build_mood_sentence(book, theme_label, category_label),
    ]
    sentences.extend(description_sentences[:2])
    sentences.append(build_reader_sentence(book, theme_label, category_label))
    sentences.append(build_point_sentence(book))
    sentences.append(build_closing_sentence(book, theme_label, category_label))

    unique_sentences: List[str] = []
    seen = set()
    for sentence in sentences:
        normalized = ensure_sentence_completion(sentence)
        if not normalized:
            continue
        key = normalized.lower()
        if key in seen:
            continue
        seen.add(key)
        unique_sentences.append(normalized)

    if len(unique_sentences) < 4:
        unique_sentences.append(
            ensure_sentence_completion(
                f"{theme_label} 흐름과 {category_label} 매력을 함께 살펴보고 싶은 독자라면 끝까지 읽어볼 이유가 충분한 책입니다."
            )
        )

    return "\n".join(unique_sentences[:5]).strip()


def build_book_overview(book: Book) -> Dict[str, str]:
    theme_label = get_theme_label(book.theme)
    category_label = get_category_label(book.category)

    return {
        "핵심 주제": ensure_sentence_completion(build_overview_topic(book, theme_label, category_label)),
        "책 분위기": ensure_sentence_completion(build_overview_mood(book, theme_label, category_label)),
        "추천 독자": ensure_sentence_completion(build_overview_reader(book, theme_label, category_label)),
        "읽기 포인트": ensure_sentence_completion(build_overview_point(book, theme_label, category_label)),
    }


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
        theme_label = get_theme_label(book.theme)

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
    return {
        "all": db.query(func.count(Book.id)).filter(build_search_filter(query_text, "all")).scalar() or 0,
        "book": db.query(func.count(Book.id)).filter(build_search_filter(query_text, "book")).scalar() or 0,
        "author": db.query(func.count(Book.id)).filter(build_search_filter(query_text, "author")).scalar() or 0,
        "publisher": db.query(func.count(Book.id)).filter(build_search_filter(query_text, "publisher")).scalar() or 0,
    }


def expand_category_keywords(category_names: List[str]) -> List[str]:
    """카테고리명 + 동의어 확장"""
    keywords = set()
    for name in category_names:
        if not name:
            continue
        normalized = name.strip().lower()
        if not normalized:
            continue
        keywords.add(normalized)
        for alias in CATEGORY_TEXT_ALIASES.get(name.strip(), []):
            keywords.add(alias.lower())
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
        conditions.append(Book.category.ilike(f"%{keyword}%"))

    if not conditions:
        return None

    return or_(*conditions)


def build_named_category_filter(db: Session, normalized_category: str):
    category_keywords = ALL_BOOK_CATEGORY_KEYWORDS.get(normalized_category, [])
    if not category_keywords:
        return None

    category_conditions = []
    matched_category_ids = [
        category_id
        for (category_id,) in db.query(Category.id)
        .filter(Category.name.in_(category_keywords))
        .all()
    ]
    if matched_category_ids:
        category_conditions.append(Book.category_id.in_(matched_category_ids))

    for token in category_keywords:
        like_pattern = f"%{token.lower()}%"
        category_conditions.append(func.lower(func.coalesce(Book.category, "")).like(like_pattern))

    if not category_conditions:
        return None

    return or_(*category_conditions)


def build_bestseller_category_filter(db: Session, normalized_category: str):
    rule = BESTSELLER_CATEGORY_RULES.get(normalized_category)
    if not rule:
        return None

    category_conditions = []
    category_names = [name for name in rule.get("names", []) if name]
    category_codes = [code.strip().lower() for code in rule.get("codes", []) if code]

    matched_category_ids = [
        category_id
        for (category_id,) in db.query(Category.id)
        .filter(Category.name.in_(category_names))
        .all()
    ]
    if matched_category_ids:
        category_conditions.append(Book.category_id.in_(matched_category_ids))

    exact_values = sorted(
        {
            normalized_category,
            *category_codes,
            *[name.strip().lower() for name in category_names],
        }
    )
    if exact_values:
        category_conditions.append(func.lower(func.coalesce(Book.category, "")).in_(exact_values))

    if not category_conditions:
        return None

    return or_(*category_conditions)


@router.get("/all")
def get_all_books(
    q: Optional[str] = Query(None, description="검색 키워드"),
    category: str = Query("all", description="카테고리 키 (all|novel|humanities|economics|science|art|essay)"),
    sort: str = Query("recent", pattern="^(recent|popular|review|rating|price-low|price-high)$"),
    page: int = Query(1, ge=1, description="페이지 번호"),
    limit: int = Query(20, ge=1, le=100, description="페이지당 도서 개수"),
    db: Session = Depends(get_db),
):
    """전체 도서 목록 조회 (페이징/필터/정렬 지원)"""
    query = db.query(Book)

    keyword = (q or "").strip()
    if keyword:
        query = query.filter(build_search_filter(keyword, "all"))

    normalized_category = (category or "all").strip().lower()
    if normalized_category != "all":
        category_filter = build_named_category_filter(db, normalized_category)
        if category_filter is not None:
            query = query.filter(category_filter)

    if sort == "recent":
        query = query.order_by(Book.updated_at.desc(), Book.id.desc())
    elif sort == "popular":
        query = query.order_by(Book.click_count.desc(), Book.rating.desc(), Book.id.desc())
    elif sort == "review":
        query = query.order_by(Book.review_count.desc().nullslast(), Book.rating.desc(), Book.id.desc())
    elif sort == "rating":
        query = query.order_by(Book.rating.desc(), Book.id.desc())
    elif sort == "price-low":
        query = query.order_by(Book.price.asc().nullslast(), Book.id.desc())
    else:
        query = query.order_by(Book.price.desc().nullslast(), Book.id.desc())

    total = query.count()
    total_pages = (total + limit - 1) // limit if total else 0
    offset = (page - 1) * limit
    books = query.offset(offset).limit(limit).all()

    return {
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
    }


@router.get("/popular")
def get_popular_books(
    limit: int = Query(default=20, ge=1, le=100, description="조회할 도서 개수"),
    period: Optional[str] = Query(
        None,
        pattern="^(weekly|monthly|yearly)$",
        description="기간 필터 (weekly, monthly, yearly) - 미지정시 전체",
    ),
    category: Optional[str] = Query(None, description="카테고리 필터"),
    theme: Optional[str] = Query(None, description="테마 필터"),
    db: Session = Depends(get_db),
):
    """인기 도서 조회 (기간별, 카테고리/테마 필터 지원)"""

    # 기본 쿼리
    query = db.query(Book)

    # 카테고리 필터
    if category and category != "all":
        normalized_category = category.strip().lower()
        category_filter = build_bestseller_category_filter(db, normalized_category)
        if category_filter is not None:
            query = query.filter(category_filter)
        else:
            query = query.filter(
                or_(
                    func.lower(func.coalesce(Book.category, "")) == normalized_category,
                    Book.category_id.in_(
                        [
                            category_id
                            for (category_id,) in db.query(Category.id)
                            .filter(func.lower(Category.name) == normalized_category)
                            .all()
                        ]
                    ),
                )
            )
        print(f"📚 카테고리 필터 적용: {category}")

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

    # 인기도 기준 정렬 (클릭수 우선, 평점 보조)
    query = query.order_by(Book.click_count.desc(), Book.rating.desc())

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

    return {
        "success": True,
        "data": books_with_ranking,
        "filters": {
            "period": period,
            "category": get_category_label(category) if category and category != "all" else category,
            "category_code": category,
            "theme": get_theme_label(theme) if theme and theme != "all" else theme,
            "theme_code": theme,
        },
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
        "filters": {"theme": get_theme_label(theme), "theme_code": theme, "sort": sort},
    }


@router.get("/curator-picks")
async def get_curator_picks(
    limit: int = Query(3, ge=1, le=10),
    refresh: bool = Query(default=False, description="true면 캐시를 무시하고 AI 추천을 재생성합니다."),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """큐레이터 추천 도서 (6시간 캐시 + AI 도서 선택 + AI 멘트)"""
    try:
        cache_key = _build_curator_cache_key(limit)
        now = datetime.utcnow()

        snapshot = (
            db.query(CuratorPickSnapshot)
            .filter(CuratorPickSnapshot.cache_key == cache_key)
            .first()
        )

        if snapshot and not refresh:
            try:
                cached_data = json.loads(snapshot.payload_json or "[]")
                if isinstance(cached_data, list):
                    is_fresh = bool(snapshot.expires_at and snapshot.expires_at > now)
                    return {
                        "success": True,
                        "cached": True,
                        "cache_fresh": is_fresh,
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
    query = db.query(Book)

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
        normalized_category = category.strip().lower()
        category_filter = build_named_category_filter(db, normalized_category)
        if category_filter is not None:
            query = query.filter(category_filter)
        else:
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

    total = query.count()
    total_pages = (total + limit - 1) // limit if total else 0
    offset = (page - 1) * limit
    books = query.offset(offset).limit(limit).all()

    return {
        "success": True,
        "data": [serialize_book_summary(book) for book in books],
        "pagination": {
            "total": total,
            "page": page,
            "limit": limit,
            "total_pages": total_pages,
        },
    }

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
        # 대분류 카테고리 조회
        parent_categories = (
            db.query(Category)
            .filter(Category.parent_id == None)
            .order_by(Category.display_order)
            .all()
        )

        result = []
        total_count = 0

        for parent in parent_categories:
            # 세부 카테고리 조회
            subcategories = (
                db.query(Category)
                .filter(Category.parent_id == parent.id)
                .order_by(Category.display_order)
                .all()
            )

            subcategories_payload = []

            # 부모 카테고리 직접 매핑 + 텍스트 매핑 집계
            parent_filter = build_category_match_filter([parent.id], [parent.name])
            parent_base = db.query(func.count(Book.id))
            if parent_filter is not None:
                parent_base = parent_base.filter(parent_filter)
            if q:
                parent_base = parent_base.filter(build_search_filter(q, search_type))
            parent_count = parent_base.scalar() or 0

            for sub in subcategories:
                sub_filter = build_category_match_filter([sub.id], [sub.name])

                # 검색어가 있으면 해당 카테고리의 검색 결과 개수 계산
                count_query = db.query(func.count(Book.id))
                if sub_filter is not None:
                    count_query = count_query.filter(sub_filter)
                if q:
                    count_query = count_query.filter(build_search_filter(q, search_type))

                count = count_query.scalar() or 0

                parent_count += count

                subcategories_payload.append(
                    {"id": sub.id, "name": sub.name, "count": count}
                )

            # 대분류 전체 개수 (자신 + 모든 세부 카테고리)
            if q:
                # 검색어가 있을 때는 세부 카테고리 검색 결과 합계
                category_count = parent_count
            else:
                # 검색어가 없을 때는 해당 대분류의 모든 도서
                # (대분류 자체에 속한 도서는 없다고 가정, 모두 세부 카테고리에 속함)
                category_count = parent_count

            total_count += category_count

            result.append(
                {
                    "id": parent.id,
                    "name": parent.name,
                    "count": category_count,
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

        return {
            "success": True,
            "data": result,
            "total": total_count,
            "search_type_counts": search_type_counts,
        }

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
        from sqlalchemy import case
        
        query_lower = q.lower().strip()
        keywords = query_lower.split()
        
        # 기본 검색 쿼리
        base_query = db.query(Book).filter(build_search_filter(q, search_type))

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
        total = base_query.count()
        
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

        return {
            "success": True,
            "total": total,
            "limit": limit,
            "offset": offset,
            "search_type": search_type,
            "data": [serialize_book_summary(book) for book in books],
        }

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
    current_book = db.query(Book).filter(Book.id == book_id).first()
    if not current_book:
        raise HTTPException(status_code=404, detail="Book not found")

    related_books = (
        db.query(Book)
        .filter(Book.theme == current_book.theme)
        .filter(Book.id != book_id)
        .order_by(func.random())
        .limit(limit)
        .all()
    )

    return {
        "success": True,
        "current_book_theme": get_theme_label(current_book.theme),
        "current_book_theme_code": current_book.theme,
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
