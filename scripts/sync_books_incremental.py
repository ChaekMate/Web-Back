"""
네이버 책 API 기반 증분 동기화 스크립트.

기능:
- mode=refresh: 최신 데이터 중심 증분 업데이트
- mode=backfill: 목표 권수까지 업서트하며 증량
"""

from __future__ import annotations

import argparse
import random
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime, date
from pathlib import Path
from typing import Iterable, Optional

import requests

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models.book import Book  # noqa: E402

NAVER_API_URL = "https://openapi.naver.com/v1/search/book.json"

BOOK_SYNC_QUERIES: dict[str, list[str]] = {
    "work": [
        "경제", "경영", "비즈니스", "리더십", "마케팅",
        "창업", "재테크", "투자", "업무", "생산성",
        "프로그래밍", "IT", "개발자", "데이터", "AI",
    ],
    "healing": [
        "소설", "에세이", "문학", "감성", "힐링",
        "위로", "여행", "사랑", "일상", "시집",
        "산문", "자연", "삶", "관계", "행복",
    ],
    "growth": [
        "인문", "철학", "역사", "심리학", "사회학",
        "과학", "교양", "고전", "사상", "인류학",
        "언어학", "지식", "학습", "독서", "글쓰기",
    ],
    "goals": [
        "습관", "목표", "동기부여", "루틴", "실행",
        "성장", "자기관리", "집중", "시간관리", "계획",
    ],
}

THEME_KEYWORDS = {
    "work": ["경제", "경영", "비즈니스", "마케팅", "업무", "IT", "개발"],
    "healing": ["소설", "에세이", "문학", "힐링", "위로", "감성"],
    "growth": ["인문", "철학", "역사", "과학", "심리", "사회", "교양"],
    "goals": ["습관", "목표", "동기", "루틴", "실행", "성공"],
}

HTML_TAG_RE = re.compile(r"<[^<]+?>")

BOOK_FIELD_LIMITS = {
    "title": 500,
    "author": 200,
    "publisher": 200,
    "cover_image": 500,
    "theme": 50,
    "category": 100,
}


@dataclass
class SyncStats:
    fetched_items: int = 0
    inserted: int = 0
    updated: int = 0
    skipped: int = 0
    request_count: int = 0


def clean_html_tags(text: str) -> str:
    return HTML_TAG_RE.sub("", text or "").strip()


def clamp_text(value: str, limit: int) -> str:
    return str(value or "").strip()[:limit]


def parse_pub_date(raw: str) -> Optional[date]:
    if not raw or len(raw) != 8:
        return None
    try:
        return datetime.strptime(raw, "%Y%m%d").date()
    except ValueError:
        return None


def parse_price(item: dict) -> int:
    for key in ("discount", "price"):
        raw = str(item.get(key) or "").strip()
        if raw.isdigit():
            parsed = int(raw)
            if parsed > 0:
                return parsed
    return 15000


def normalize_isbn(raw: str) -> str:
    tokens = [token.strip() for token in str(raw or "").split() if token.strip()]
    if not tokens:
        return ""
    tokens_sorted = sorted(tokens, key=len, reverse=True)
    return tokens_sorted[0][:20]


def determine_theme(default_theme: str, title: str, description: str) -> str:
    text = f"{title} {description}".lower()
    scores = {theme: 0 for theme in THEME_KEYWORDS}
    for theme, keywords in THEME_KEYWORDS.items():
        for keyword in keywords:
            if keyword.lower() in text:
                scores[theme] += 1
    best_theme = max(scores, key=scores.get)
    return best_theme if scores[best_theme] > 0 else default_theme


def search_naver_books(query: str, display: int, start: int, sort: str) -> list[dict]:
    headers = {
        "X-Naver-Client-Id": settings.NAVER_CLIENT_ID,
        "X-Naver-Client-Secret": settings.NAVER_CLIENT_SECRET,
    }
    params = {
        "query": query,
        "display": display,
        "start": start,
        "sort": sort,  # sim | date
    }
    response = requests.get(NAVER_API_URL, headers=headers, params=params, timeout=12)
    if response.status_code != 200:
        print(f"    ❌ API 오류: status={response.status_code}, query={query}, start={start}")
        return []
    payload = response.json()
    return payload.get("items", []) or []


def build_book_payload(item: dict, default_theme: str) -> dict:
    title = clamp_text(clean_html_tags(item.get("title", "")) or "제목 없음", BOOK_FIELD_LIMITS["title"])
    author = clamp_text(clean_html_tags(item.get("author", "")) or "저자 미상", BOOK_FIELD_LIMITS["author"])
    description = clean_html_tags(item.get("description", ""))[:1000]
    theme = clamp_text(determine_theme(default_theme, title, description), BOOK_FIELD_LIMITS["theme"])
    return {
        "title": title,
        "author": author,
        "publisher": clamp_text(clean_html_tags(item.get("publisher", "")), BOOK_FIELD_LIMITS["publisher"]),
        "isbn": normalize_isbn(item.get("isbn", "")),
        "cover_image": clamp_text(item.get("image", "") or "", BOOK_FIELD_LIMITS["cover_image"]),
        "description": description,
        "price": parse_price(item),
        "theme": theme,
        "category": clamp_text(theme, BOOK_FIELD_LIMITS["category"]),
        "published_date": parse_pub_date(item.get("pubdate", "")),
    }


def upsert_book(db, payload: dict) -> str:
    isbn = payload.get("isbn") or ""
    existing = None

    if isbn:
        existing = db.query(Book).filter(Book.isbn == isbn).first()

    if existing is None:
        existing = (
            db.query(Book)
            .filter(Book.title == payload["title"], Book.author == payload["author"])
            .first()
        )

    if existing is None:
        db.add(
            Book(
                title=payload["title"],
                author=payload["author"],
                publisher=payload["publisher"],
                isbn=isbn or None,
                cover_image=payload["cover_image"],
                description=payload["description"],
                price=payload["price"],
                rating=round(random.uniform(3.8, 4.9), 1),
                review_count=random.randint(20, 300),
                theme=payload["theme"],
                category=payload["category"],
                is_popular=False,
                is_curator_pick=False,
                published_date=payload["published_date"],
            )
        )
        return "inserted"

    changed = False
    fields = [
        "title", "author", "publisher", "cover_image", "description", "price", "theme", "category", "published_date",
    ]
    for field in fields:
        next_value = payload.get(field)
        if next_value is None:
            continue
        if getattr(existing, field) != next_value:
            setattr(existing, field, next_value)
            changed = True

    if isbn and existing.isbn != isbn:
        existing.isbn = isbn
        changed = True

    return "updated" if changed else "skipped"


def iter_queries() -> Iterable[tuple[str, str]]:
    for theme, queries in BOOK_SYNC_QUERIES.items():
        for query in queries:
            yield theme, query


def run_sync(
    mode: str,
    target_total: Optional[int],
    display: int,
    max_pages_per_query: int,
    sleep_seconds: float,
    commit_batch: int,
) -> None:
    if not settings.NAVER_CLIENT_ID or not settings.NAVER_CLIENT_SECRET:
        raise RuntimeError("NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 설정이 필요합니다.")

    sort = "date" if mode == "refresh" else "sim"
    db = SessionLocal()
    stats = SyncStats()
    pending = 0

    try:
        before_total = db.query(Book).count()
        print(f"📚 동기화 시작: mode={mode}, current_total={before_total}")
        if target_total:
            print(f"🎯 목표 권수: {target_total}")

        stop = False
        for theme, query in iter_queries():
            if stop:
                break
            print(f"\n🔎 [{theme}] query={query}")
            for page_index in range(max_pages_per_query):
                start = 1 + (page_index * display)
                if start > 1000:
                    break

                if target_total and before_total + stats.inserted >= target_total:
                    stop = True
                    break

                items = search_naver_books(query=query, display=display, start=start, sort=sort)
                stats.request_count += 1
                if not items:
                    break

                print(f"  • start={start}, fetched={len(items)}")
                for item in items:
                    payload = build_book_payload(item, default_theme=theme)
                    action = upsert_book(db, payload)
                    stats.fetched_items += 1
                    if action == "inserted":
                        stats.inserted += 1
                    elif action == "updated":
                        stats.updated += 1
                    else:
                        stats.skipped += 1
                    pending += 1

                    if pending >= commit_batch:
                        db.commit()
                        pending = 0

                time.sleep(max(0.0, sleep_seconds))

        if pending:
            db.commit()

        after_total = db.query(Book).count()
        print("\n" + "=" * 64)
        print("✅ 동기화 완료")
        print(f"요청 수:         {stats.request_count}")
        print(f"수집 아이템:      {stats.fetched_items}")
        print(f"신규 추가:        {stats.inserted}")
        print(f"기존 업데이트:    {stats.updated}")
        print(f"변경 없음:        {stats.skipped}")
        print(f"도서 총권수:      {before_total} -> {after_total}")
        print("=" * 64)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="네이버 도서 증분 동기화")
    parser.add_argument("--mode", choices=["refresh", "backfill"], default="refresh")
    parser.add_argument("--target-total", type=int, default=None, help="총 도서 목표 권수 (예: 5000)")
    parser.add_argument("--display", type=int, default=100, help="API 요청당 조회 수 (최대 100)")
    parser.add_argument("--max-pages-per-query", type=int, default=2, help="쿼리별 최대 페이지 수")
    parser.add_argument("--sleep-seconds", type=float, default=0.2, help="API 호출 간 대기 시간(초)")
    parser.add_argument("--commit-batch", type=int, default=200, help="배치 커밋 단위")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    max_pages_per_query = args.max_pages_per_query
    target_total = args.target_total

    if args.mode == "backfill":
        if target_total is None:
            target_total = 5000
        if args.max_pages_per_query == 2:
            max_pages_per_query = 10

    run_sync(
        mode=args.mode,
        target_total=target_total,
        display=max(1, min(100, int(args.display))),
        max_pages_per_query=max(1, max_pages_per_query),
        sleep_seconds=max(0.0, float(args.sleep_seconds)),
        commit_batch=max(1, int(args.commit_batch)),
    )


if __name__ == "__main__":
    main()
