from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

import requests
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.book import Book
from app.services.affiliate_service import AffiliateService

HTML_TAG_RE = re.compile(r"<[^<]+?>")
THEME_KEYWORDS = {
    "work": ["경제", "경영", "비즈니스", "마케팅", "업무", "IT", "개발"],
    "healing": ["소설", "에세이", "문학", "힐링", "위로", "감성"],
    "growth": ["인문", "철학", "역사", "과학", "심리", "사회", "교양"],
    "goals": ["습관", "목표", "동기", "루틴", "실행", "성공"],
}
NAVER_SEARCH_URL = "https://openapi.naver.com/v1/search/book.json"


def _clean_html(value: Any) -> str:
    return HTML_TAG_RE.sub("", str(value or "")).strip()


def _normalize_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()


def _normalize_isbn(value: Any) -> str:
    tokens = [token.strip() for token in str(value or "").split() if token.strip()]
    if not tokens:
        return ""
    return sorted(tokens, key=len, reverse=True)[0][:20]


def _primary_author(value: Any) -> str:
    text = str(value or "").replace("^", ",")
    parts = [part.strip() for part in text.split(",") if part.strip()]
    return parts[0] if parts else str(value or "").strip()


def _upgrade_cover_image(url: Any) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    raw = raw.replace("http://", "https://")
    if "bookthumb-phinf.pstatic.net" in raw and "?type=" in raw:
        raw = raw.split("?", 1)[0]
    return raw


def _parse_date(value: Any) -> date | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _description_is_weak(value: Any) -> bool:
    text = _clean_html(value)
    if not text:
        return True
    if text.endswith(("...", "..", "…", "⋯")):
        return True
    return len(text) < 120


def _determine_theme(default_theme: str, title: str, description: str) -> str:
    text = f"{title} {description}".lower()
    scores = {theme: 0 for theme in THEME_KEYWORDS}
    for theme, keywords in THEME_KEYWORDS.items():
        for keyword in keywords:
            if keyword.lower() in text:
                scores[theme] += 1
    best_theme = max(scores, key=scores.get)
    return best_theme if scores[best_theme] > 0 else default_theme


class CommercialBookDataService:
    @classmethod
    def _normalize_naver_item(cls, item: dict, default_theme: str) -> dict:
        title = _clean_html(item.get("title") or "제목 없음")
        author = _clean_html(item.get("author") or "저자 미상").replace("^", ", ")
        description = _clean_html(item.get("description") or "")
        return {
            "source_name": "naver",
            "title": title,
            "author": author,
            "publisher": _clean_html(item.get("publisher")),
            "isbn": _normalize_isbn(item.get("isbn")),
            "cover_image": _upgrade_cover_image(item.get("image") or ""),
            "description": description,
            "price": int(item.get("discount") or item.get("price") or 0),
            "published_date": _parse_date(item.get("pubdate")),
            "theme": _determine_theme(default_theme, title, description),
        }

    @classmethod
    def _search_naver(cls, query: str, page: int, size: int, search_type: str, default_theme: str) -> list[dict]:
        if not settings.NAVER_CLIENT_ID or not settings.NAVER_CLIENT_SECRET:
            return []

        headers = {
            "X-Naver-Client-Id": settings.NAVER_CLIENT_ID,
            "X-Naver-Client-Secret": settings.NAVER_CLIENT_SECRET,
        }
        params: dict[str, Any] = {
            "query": query,
            "display": max(1, min(100, size)),
            "start": 1 + ((max(1, page) - 1) * size),
            "sort": "sim",
        }
        if search_type == "author":
            params["d_auth"] = query
        elif search_type == "publisher":
            params["d_publ"] = query
        elif search_type == "book":
            params["d_titl"] = query

        try:
            response = requests.get(NAVER_SEARCH_URL, headers=headers, params=params, timeout=10)
            if response.status_code != 200:
                return []
            items = (response.json() or {}).get("items") or []
            return [{**cls._normalize_naver_item(item, default_theme), "sources": [cls._normalize_naver_item(item, default_theme)]} for item in items]
        except requests.RequestException:
            return []

    @classmethod
    def search_catalog(cls, query: str, page: int = 1, size: int = 20, search_type: str = "all", default_theme: str = "growth") -> list[dict]:
        return cls._search_naver(query, page, size, search_type, default_theme)

    @classmethod
    def has_low_quality_cover(cls, cover_image: str | None) -> bool:
        value = str(cover_image or "").strip().lower()
        return not value or "?type=m1" in value

    @classmethod
    def cover_quality_score(cls, cover_image: str | None, source_name: str | None = None) -> int:
        value = str(cover_image or "").strip().lower()
        if not value:
            return 0
        score = 10
        if "naver" in str(source_name or "").lower():
            score += 60
        if "bookthumb-phinf.pstatic.net" in value:
            score += 15
        if value.endswith(".jpg") or value.endswith(".jpeg"):
            score += 5
        if "?type=m1" in value:
            score -= 30
        return score

    @classmethod
    def _candidate_score(cls, book: Book, payload: dict) -> int:
        score = 0
        book_isbn = _normalize_isbn(book.isbn)
        candidate_isbn = _normalize_isbn(payload.get("isbn"))
        if book_isbn and candidate_isbn and book_isbn == candidate_isbn:
            score += 200

        book_title = _normalize_text(book.title)
        candidate_title = _normalize_text(payload.get("title"))
        if book_title and candidate_title:
            if book_title == candidate_title:
                score += 60
            elif book_title in candidate_title or candidate_title in book_title:
                score += 35

        book_author = _normalize_text(book.author)
        candidate_author = _normalize_text(payload.get("author"))
        if book_author and candidate_author:
            if book_author == candidate_author:
                score += 30
            elif book_author in candidate_author or candidate_author in book_author:
                score += 15

        if payload.get("published_date"):
            score += 10
        if payload.get("price"):
            score += 10
        if payload.get("description"):
            score += min(12, len(str(payload.get("description") or "").strip()) // 120)
        if payload.get("cover_image") and not cls.has_low_quality_cover(payload.get("cover_image")):
            score += 5
        return score

    @classmethod
    def _apply_catalog_enrichment(cls, db: Session, book: Book, payload: dict) -> bool:
        del db
        changed = False
        candidate_cover = _upgrade_cover_image(payload.get("cover_image"))
        if candidate_cover and cls.cover_quality_score(candidate_cover, "naver") > cls.cover_quality_score(book.cover_image, book.source_name):
            if book.cover_image != candidate_cover:
                book.cover_image = candidate_cover
                changed = True

        if payload.get("published_date") and book.published_date != payload.get("published_date"):
            book.published_date = payload["published_date"]
            changed = True

        if payload.get("price") and book.price != payload.get("price"):
            book.price = payload["price"]
            changed = True

        description = _clean_html(payload.get("description") or "")
        current_description = _clean_html(book.description or "")
        if description and (
            not current_description
            or _description_is_weak(current_description)
            or len(description) > len(current_description) + 80
        ):
            if book.description != description:
                book.description = description
                changed = True

        if payload.get("publisher") and book.publisher != payload.get("publisher"):
            book.publisher = payload["publisher"]
            changed = True

        if payload.get("theme") and book.theme != payload.get("theme"):
            book.theme = payload["theme"]
            changed = True

        if changed:
            book.source_name = "naver"
            book.metadata_synced_at = datetime.utcnow()
            AffiliateService.hydrate_book_links(book)
        return changed

    @classmethod
    def enrich_book_from_catalog(cls, db: Session, book: Book) -> bool:
        candidates: list[dict] = []
        seen_keys: set[str] = set()
        queries: list[tuple[str, str]] = []
        primary_author = _primary_author(book.author)

        if book.isbn:
            queries.append((book.isbn, "all"))
        if book.title and primary_author:
            queries.append((f"{book.title} {primary_author}", "all"))
        if book.title:
            queries.append((book.title, "book"))
        if primary_author:
            queries.append((primary_author, "author"))

        for query, search_type in queries:
            for payload in cls.search_catalog(
                query=query,
                page=1,
                size=10,
                search_type=search_type,
                default_theme=book.theme or "growth",
            ):
                key = _normalize_isbn(payload.get("isbn")) or f"{_normalize_text(payload.get('title'))}:{_normalize_text(payload.get('author'))}"
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                candidates.append(payload)

        if not candidates:
            return False

        best = max(candidates, key=lambda payload: cls._candidate_score(book, payload))
        if cls._candidate_score(book, best) < 40:
            return False
        return cls._apply_catalog_enrichment(db, book, best)

    @classmethod
    def backfill_missing_catalog_metadata(cls, db: Session, limit: int = 300) -> dict:
        targets = (
            db.query(Book)
            .filter(
                (Book.published_date.is_(None))
                | (Book.price.is_(None))
                | (Book.price == 0)
                | (Book.description.is_(None))
                | (func.length(func.coalesce(Book.description, "")) < 120)
                | (Book.description.like("%..."))
                | (Book.description.like("%…"))
                | (Book.source_name.is_(None))
                | (~Book.source_name.ilike("%naver%"))
                | (Book.cover_image.like("%type=m1%"))
                | (Book.cover_image.is_(None))
            )
            .order_by(Book.id.desc())
            .limit(limit)
            .all()
        )

        updated = 0
        for book in targets:
            if cls.enrich_book_from_catalog(db, book):
                updated += 1

        if updated:
            db.commit()

        return {"targets": len(targets), "updated": updated}
