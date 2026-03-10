"""
네이버 API 기준 표지 이미지 전수 보강 스크립트.

- 카카오/빈 표지 이미지를 우선 대상으로 처리
- ISBN 우선, 실패 시 제목+저자 검색
- cover_image는 네이버 API 응답 image 값으로만 저장
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Optional

import requests
from sqlalchemy import or_

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models.book import Book  # noqa: E402
from scripts.sync_books_incremental import clean_html_tags, normalize_isbn  # noqa: E402

NAVER_API_URL = "https://openapi.naver.com/v1/search/book.json"


def search_naver_book(query: str) -> Optional[dict]:
    if not query.strip():
        return None

    headers = {
        "X-Naver-Client-Id": settings.NAVER_CLIENT_ID,
        "X-Naver-Client-Secret": settings.NAVER_CLIENT_SECRET,
    }
    params = {
        "query": query,
        "display": 10,
        "start": 1,
        "sort": "sim",
    }
    response = requests.get(NAVER_API_URL, headers=headers, params=params, timeout=12)
    if response.status_code != 200:
        return None
    items = response.json().get("items", []) or []
    return items[0] if items else None


def pick_naver_item(book: Book) -> Optional[dict]:
    isbn = normalize_isbn(book.isbn or "")
    author = clean_html_tags(book.author or "").replace("^", " ").strip()
    title = clean_html_tags(book.title or "").strip()

    if isbn:
        item = search_naver_book(isbn)
        if item:
            return item

    item = search_naver_book(f"{title} {author}".strip())
    if item:
        return item

    return search_naver_book(title)


def run(limit: int, sleep_seconds: float) -> None:
    if not settings.NAVER_CLIENT_ID or not settings.NAVER_CLIENT_SECRET:
        raise RuntimeError("NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 설정이 필요합니다.")

    db = SessionLocal()
    updated = 0
    skipped = 0
    try:
        query = (
            db.query(Book)
            .filter(
                or_(
                    Book.cover_image.is_(None),
                    Book.cover_image == "",
                    Book.cover_image.ilike("%kakaocdn%"),
                    Book.source_name.is_(None),
                    Book.source_name != "naver",
                )
            )
            .order_by(Book.id.asc())
        )

        if limit > 0:
            query = query.limit(limit)

        books = query.all()
        print(f"🖼️ 네이버 표지 보강 시작: total={len(books)}")

        for index, book in enumerate(books, start=1):
            item = pick_naver_item(book)
            image = str((item or {}).get("image") or "").strip()
            if not image:
                skipped += 1
                continue

            book.cover_image = image
            book.source_name = "naver"
            updated += 1

            if index % 50 == 0:
                db.commit()
                print(f"  • processed={index} updated={updated} skipped={skipped}")

            if sleep_seconds > 0:
                time.sleep(sleep_seconds)

        db.commit()
        print(f"✅ 네이버 표지 보강 완료: updated={updated}, skipped={skipped}")
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="0이면 전체 처리")
    parser.add_argument("--sleep", type=float, default=0.08)
    args = parser.parse_args()
    run(limit=args.limit, sleep_seconds=args.sleep)


if __name__ == "__main__":
    main()
