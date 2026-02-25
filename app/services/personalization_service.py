"""
사용자 독서 성향 분석 및 개인화 적합도 서비스
"""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.book import Book
from app.models.book_review import BookReview
from app.models.user import User
from app.models.user_taste_profile import UserTasteProfile
from app.models.wishlist import Wishlist


class PersonalizationService:
    """사용자 취향 기반 개인화 서비스"""

    TOKEN_SPLIT_PATTERN = re.compile(r"[,\^/|#;]+")
    WORD_PATTERN = re.compile(r"[0-9a-zA-Z가-힣]{2,}")
    STOPWORDS = {
        "도서",
        "책",
        "저자",
        "작가",
        "독자",
        "이야기",
        "대한",
        "위한",
        "그리고",
        "있다",
        "있는",
        "하는",
        "합니다",
        "에서",
        "으로",
        "에게",
        "하다",
        "the",
        "and",
        "for",
        "with",
        "this",
        "that",
        "book",
        "books",
    }

    @staticmethod
    def _dedupe_keep_order(values: List[int]) -> List[int]:
        return list(dict.fromkeys(values))

    @staticmethod
    def _split_tags(raw: Optional[str]) -> List[str]:
        if not raw:
            return []
        values = [
            value.strip().lower()
            for chunk in PersonalizationService.TOKEN_SPLIT_PATTERN.split(raw)
            for value in chunk.split(",")
        ]
        return [value for value in values if value]

    @staticmethod
    def _extract_text_tokens(text: Optional[str]) -> List[str]:
        if not text:
            return []

        lowered = text.lower()
        tokens = PersonalizationService.WORD_PATTERN.findall(lowered)
        results: List[str] = []

        for token in tokens:
            if len(token) < 2:
                continue
            if token.isdigit():
                continue
            if token in PersonalizationService.STOPWORDS:
                continue
            results.append(token)
        return results

    @staticmethod
    def _extract_book_keywords(book: Book) -> List[str]:
        tokens = set(PersonalizationService._split_tags(book.keywords))
        tokens.update(PersonalizationService._extract_text_tokens(book.title))
        tokens.update(
            PersonalizationService._extract_text_tokens((book.description or "")[:280])
        )
        return [token for token in tokens if token]

    @staticmethod
    def _counter_to_weighted(counter: Counter, top_k: int) -> List[dict]:
        if not counter:
            return []
        items = counter.most_common(top_k)
        total = sum(score for _, score in items)
        if total <= 0:
            return []
        return [
            {"name": name, "weight": round(score / total, 4)}
            for name, score in items
        ]

    @staticmethod
    def _weighted_to_map(raw: Optional[str]) -> Dict[str, float]:
        if not raw:
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        if not isinstance(parsed, list):
            return {}

        result: Dict[str, float] = {}
        for item in parsed:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip().lower()
            weight = float(item.get("weight", 0.0) or 0.0)
            if not name or weight <= 0:
                continue
            result[name] = weight
        return result

    @staticmethod
    def _build_profile_summary(
        preferred_themes: List[dict],
        preferred_categories: List[dict],
        avoided_themes: List[dict],
        page_avg: Optional[int],
        page_min: Optional[int],
        page_max: Optional[int],
    ) -> str:
        theme_text = ", ".join(
            f"{item['name']}({round(item['weight'] * 100)}%)"
            for item in preferred_themes[:2]
        )
        category_text = ", ".join(item["name"] for item in preferred_categories[:2])
        avoided_text = ", ".join(item["name"] for item in avoided_themes[:2])

        parts: List[str] = []
        if theme_text:
            parts.append(f"선호 테마는 {theme_text} 중심입니다.")
        if category_text:
            parts.append(f"카테고리는 {category_text} 성향이 강합니다.")
        if page_avg:
            parts.append(
                f"선호 분량은 평균 {page_avg}쪽 (대략 {page_min or page_avg}~{page_max or page_avg}쪽)입니다."
            )
        if avoided_text:
            parts.append(f"회피 성향은 {avoided_text}에서 관찰됩니다.")
        if not parts:
            return "아직 충분한 데이터가 없어 기본 성향으로 분석되었습니다."
        return " ".join(parts)

    @staticmethod
    def _calculate_confidence(
        explicit_count: int,
        behavior_count: int,
        preferred_theme_count: int,
    ) -> float:
        score = 0.3
        score += min(0.4, explicit_count * 0.1)
        score += min(0.15, behavior_count * 0.02)
        score += min(0.1, preferred_theme_count * 0.02)
        return round(max(0.2, min(0.98, score)), 3)

    @staticmethod
    def analyze_and_save_profile(
        db: Session,
        user: User,
        favorite_book_ids: List[int],
        avoided_book_ids: Optional[List[int]] = None,
        include_behavior_signals: bool = True,
    ) -> Tuple[UserTasteProfile, List[int]]:
        """
        사용자의 명시적/암묵적 신호를 기반으로 성향 프로파일 생성 및 저장
        """
        favorite_ids = PersonalizationService._dedupe_keep_order(favorite_book_ids)
        avoided_ids = PersonalizationService._dedupe_keep_order(avoided_book_ids or [])

        combined_ids = list(dict.fromkeys(favorite_ids + avoided_ids))
        books = db.query(Book).filter(Book.id.in_(combined_ids)).all() if combined_ids else []
        book_map = {book.id: book for book in books}

        favorite_books = [book_map[book_id] for book_id in favorite_ids if book_id in book_map]
        missing_ids = [book_id for book_id in combined_ids if book_id not in book_map]

        if len(favorite_books) < 2:
            raise ValueError("At least 2 valid favorite books are required")

        preferred_themes = Counter()
        preferred_categories = Counter()
        preferred_keywords = Counter()
        avoided_themes = Counter()
        avoided_categories = Counter()
        weighted_pages: List[Tuple[int, float]] = []

        behavior_signal_count = 0

        def accumulate_positive(book: Book, weight: float) -> None:
            theme = (book.theme or "").strip().lower()
            if theme:
                preferred_themes[theme] += weight * 2.0

            for category in PersonalizationService._split_tags(book.category):
                preferred_categories[category] += weight * 1.5

            for keyword in PersonalizationService._extract_book_keywords(book):
                preferred_keywords[keyword] += weight

            if book.page_count and book.page_count > 0:
                weighted_pages.append((book.page_count, weight))

        def accumulate_negative(book: Book, weight: float) -> None:
            theme = (book.theme or "").strip().lower()
            if theme:
                avoided_themes[theme] += weight * 2.0

            for category in PersonalizationService._split_tags(book.category):
                avoided_categories[category] += weight * 1.5

        for book in favorite_books:
            accumulate_positive(book, 1.4)

        for avoided_id in avoided_ids:
            book = book_map.get(avoided_id)
            if book:
                accumulate_negative(book, 1.3)

        if include_behavior_signals:
            explicit_set = set(favorite_ids)
            explicit_avoid_set = set(avoided_ids)

            wishlist_books = (
                db.query(Book)
                .join(Wishlist, Wishlist.book_id == Book.id)
                .filter(Wishlist.user_id == user.id)
                .all()
            )
            for book in wishlist_books:
                if book.id in explicit_set or book.id in explicit_avoid_set:
                    continue
                accumulate_positive(book, 0.7)
                behavior_signal_count += 1

            positive_reviews = (
                db.query(BookReview, Book)
                .join(Book, Book.id == BookReview.book_id)
                .filter(BookReview.user_id == user.id, BookReview.rating >= 4)
                .all()
            )
            for review, book in positive_reviews:
                if book.id in explicit_set or book.id in explicit_avoid_set:
                    continue
                weight = 0.7 + (float(review.rating) - 3.0) * 0.2
                accumulate_positive(book, weight)
                behavior_signal_count += 1

            negative_reviews = (
                db.query(BookReview, Book)
                .join(Book, Book.id == BookReview.book_id)
                .filter(BookReview.user_id == user.id, BookReview.rating <= 2)
                .all()
            )
            for review, book in negative_reviews:
                if book.id in explicit_set:
                    continue
                weight = 0.8 + (3.0 - float(review.rating)) * 0.2
                accumulate_negative(book, weight)
                behavior_signal_count += 1

        preferred_themes_data = PersonalizationService._counter_to_weighted(preferred_themes, 5)
        preferred_categories_data = PersonalizationService._counter_to_weighted(preferred_categories, 8)
        preferred_keywords_data = PersonalizationService._counter_to_weighted(preferred_keywords, 25)
        avoided_themes_data = PersonalizationService._counter_to_weighted(avoided_themes, 4)
        avoided_categories_data = PersonalizationService._counter_to_weighted(avoided_categories, 6)

        page_min: Optional[int] = None
        page_max: Optional[int] = None
        page_avg: Optional[int] = None
        if weighted_pages:
            pages = [page for page, _ in weighted_pages]
            weighted_sum = sum(page * weight for page, weight in weighted_pages)
            total_weight = sum(weight for _, weight in weighted_pages) or 1.0
            page_min = min(pages)
            page_max = max(pages)
            page_avg = int(round(weighted_sum / total_weight))

        confidence_score = PersonalizationService._calculate_confidence(
            explicit_count=len(favorite_books),
            behavior_count=behavior_signal_count,
            preferred_theme_count=len(preferred_themes_data),
        )

        summary = PersonalizationService._build_profile_summary(
            preferred_themes=preferred_themes_data,
            preferred_categories=preferred_categories_data,
            avoided_themes=avoided_themes_data,
            page_avg=page_avg,
            page_min=page_min,
            page_max=page_max,
        )

        profile = (
            db.query(UserTasteProfile)
            .filter(UserTasteProfile.user_id == user.id)
            .first()
        )

        if not profile:
            profile = UserTasteProfile(user_id=user.id)
            db.add(profile)

        profile.source_book_ids = ",".join(map(str, favorite_ids))
        profile.source_explicit_count = len(favorite_books)
        profile.source_behavior_count = behavior_signal_count
        profile.preferred_themes = json.dumps(preferred_themes_data, ensure_ascii=False)
        profile.preferred_categories = json.dumps(preferred_categories_data, ensure_ascii=False)
        profile.preferred_keywords = json.dumps(preferred_keywords_data, ensure_ascii=False)
        profile.avoided_themes = json.dumps(avoided_themes_data, ensure_ascii=False)
        profile.avoided_categories = json.dumps(avoided_categories_data, ensure_ascii=False)
        profile.page_count_min = page_min
        profile.page_count_max = page_max
        profile.page_count_avg = page_avg
        profile.confidence_score = confidence_score
        profile.profile_summary = summary
        profile.profile_version = (profile.profile_version or 0) + 1

        db.commit()
        db.refresh(profile)

        return profile, missing_ids

    @staticmethod
    def get_profile(db: Session, user_id: int) -> Optional[UserTasteProfile]:
        return (
            db.query(UserTasteProfile)
            .filter(UserTasteProfile.user_id == user_id)
            .first()
        )

    @staticmethod
    def serialize_profile(profile: UserTasteProfile) -> dict:
        def safe_load_list(raw: Optional[str]) -> List[dict]:
            if not raw:
                return []
            try:
                loaded = json.loads(raw)
            except json.JSONDecodeError:
                return []
            return loaded if isinstance(loaded, list) else []

        source_book_ids = [
            int(value)
            for value in (profile.source_book_ids or "").split(",")
            if value.strip().isdigit()
        ]

        return {
            "user_id": profile.user_id,
            "source_book_ids": source_book_ids,
            "source_explicit_count": int(profile.source_explicit_count or 0),
            "source_behavior_count": int(profile.source_behavior_count or 0),
            "preferred_themes": safe_load_list(profile.preferred_themes),
            "preferred_categories": safe_load_list(profile.preferred_categories),
            "preferred_keywords": safe_load_list(profile.preferred_keywords),
            "avoided_themes": safe_load_list(profile.avoided_themes),
            "avoided_categories": safe_load_list(profile.avoided_categories),
            "page_preference": {
                "min": profile.page_count_min,
                "max": profile.page_count_max,
                "avg": profile.page_count_avg,
            },
            "confidence_score": round(float(profile.confidence_score or 0.0), 3),
            "summary": profile.profile_summary,
            "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
        }

    @staticmethod
    def _build_fit_reason(
        book: Book,
        theme_score: float,
        category_score: float,
        keyword_score: float,
        page_score: float,
        avoid_penalty: float,
    ) -> str:
        reasons: List[str] = []
        if theme_score >= 60:
            reasons.append("선호 테마와의 일치도가 높습니다")
        if category_score >= 55:
            reasons.append("자주 읽는 카테고리와 유사합니다")
        if keyword_score >= 50:
            reasons.append("관심 키워드가 충분히 포함되어 있습니다")
        if page_score >= 60:
            reasons.append("선호 분량과 비슷합니다")
        if avoid_penalty >= 15:
            reasons.append("일부 회피 성향 요소가 있어 점수가 조정되었습니다")

        if reasons:
            return " / ".join(reasons[:2])
        return "현재 프로파일과 직접적인 겹침은 적지만 기본 품질 지표가 안정적입니다"

    @staticmethod
    def score_book_fit(profile: UserTasteProfile, book: Book) -> dict:
        """프로파일 대비 도서 적합도(0~100) 계산"""
        theme_map = PersonalizationService._weighted_to_map(profile.preferred_themes)
        category_map = PersonalizationService._weighted_to_map(profile.preferred_categories)
        keyword_map = PersonalizationService._weighted_to_map(profile.preferred_keywords)
        avoided_theme_map = PersonalizationService._weighted_to_map(profile.avoided_themes)
        avoided_category_map = PersonalizationService._weighted_to_map(profile.avoided_categories)

        theme_key = (book.theme or "").strip().lower()
        theme_score = min(100.0, theme_map.get(theme_key, 0.0) * 100.0 * 1.6)

        categories = PersonalizationService._split_tags(book.category)
        if categories:
            category_hits = [category_map.get(category, 0.0) for category in categories]
            category_score = min(
                100.0,
                ((sum(category_hits) / len(category_hits)) * 100.0 * 1.8)
                + (max(category_hits) * 100.0 * 0.4),
            )
            avoided_category_penalty = max(
                [avoided_category_map.get(category, 0.0) for category in categories] + [0.0]
            )
        else:
            category_score = 30.0
            avoided_category_penalty = 0.0

        book_tokens = PersonalizationService._extract_book_keywords(book)
        if book_tokens:
            keyword_hits = sorted([keyword_map.get(token, 0.0) for token in book_tokens], reverse=True)
            keyword_score = min(100.0, sum(keyword_hits[:10]) * 100.0 * 2.2)
        else:
            keyword_score = 25.0

        if profile.page_count_avg and book.page_count:
            distance = abs(int(book.page_count) - int(profile.page_count_avg))
            denominator = max(80.0, float(profile.page_count_avg) * 0.7)
            page_score = max(0.0, 100.0 - (distance / denominator) * 100.0)
        else:
            page_score = 50.0

        quality_score = (float(book.rating or 0.0) / 5.0) * 100.0

        avoid_penalty = min(
            50.0,
            (avoided_theme_map.get(theme_key, 0.0) * 70.0) + (avoided_category_penalty * 50.0),
        )

        fit_score = (
            (theme_score * 0.34)
            + (category_score * 0.2)
            + (keyword_score * 0.21)
            + (page_score * 0.15)
            + (quality_score * 0.1)
            - avoid_penalty
        )
        fit_score = round(max(0.0, min(100.0, fit_score)), 2)

        reason = PersonalizationService._build_fit_reason(
            book=book,
            theme_score=theme_score,
            category_score=category_score,
            keyword_score=keyword_score,
            page_score=page_score,
            avoid_penalty=avoid_penalty,
        )

        return {
            "id": book.id,
            "title": book.title,
            "author": (book.author or "").replace("^", ", "),
            "fit_score": fit_score,
            "fit_reason": reason,
            "facet_scores": {
                "theme": round(theme_score, 2),
                "category": round(category_score, 2),
                "keyword": round(keyword_score, 2),
                "page_length": round(page_score, 2),
                "quality": round(quality_score, 2),
                "avoid_penalty": round(avoid_penalty, 2),
            },
        }

    @staticmethod
    def compare_books_for_user(
        db: Session,
        user: User,
        book_ids: List[int],
    ) -> dict:
        """개인화 도서 비교 결과 생성"""
        profile = PersonalizationService.get_profile(db, user.id)
        if not profile:
            raise ValueError("Taste profile not found. Analyze profile first.")

        books = db.query(Book).filter(Book.id.in_(book_ids)).all()
        book_map = {book.id: book for book in books}

        ordered_books = [book_map[book_id] for book_id in book_ids if book_id in book_map]
        if len(ordered_books) < 2:
            raise ValueError("At least 2 valid books are required for personalized compare")

        scored_books = [
            PersonalizationService.score_book_fit(profile, book)
            for book in ordered_books
        ]
        scored_books.sort(key=lambda item: item["fit_score"], reverse=True)

        winner = scored_books[0]
        gap = winner["fit_score"] - scored_books[1]["fit_score"]
        if gap >= 8:
            recommend_reason = (
                f"성향 점수 {winner['fit_score']}점으로 비교 대상 중 가장 높은 적합도를 보입니다."
            )
        elif gap >= 3:
            recommend_reason = (
                f"근소하지만 성향 점수 우위({winner['fit_score']}점)로 더 적합합니다."
            )
        else:
            recommend_reason = (
                f"두 책 모두 유사하지만 {winner['title']}이 취향 축과 조금 더 맞습니다."
            )

        found_ids = set(book_map.keys())
        not_found_ids = [book_id for book_id in book_ids if book_id not in found_ids]

        return {
            "recommended_book_id": winner["id"],
            "recommended_reason": recommend_reason,
            "books": scored_books,
            "not_found_ids": not_found_ids,
        }
