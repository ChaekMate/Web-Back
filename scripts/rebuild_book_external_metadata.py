from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
import re
import sys
from sqlalchemy import func, or_

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from app.core.database import SessionLocal, engine  # noqa: E402
from app.models.book import Book  # noqa: E402
from app.services.book_ai_enrichment_service import BookAIEnrichmentService  # noqa: E402
from app.services.commercial_book_data_service import CommercialBookDataService  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="전체 도서 외부 메타데이터 재보강 배치")
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--limit", type=int, default=0, help="0이면 전체 대상")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--refresh-ai", action="store_true")
    parser.add_argument("--only-low-quality", action="store_true")
    parser.add_argument("--popular-first", action="store_true")
    return parser.parse_args()


def description_is_weak(value: str | None) -> bool:
    text = str(value or "").strip()
    if not text:
        return True
    if text.endswith(("...", "..", "…", "⋯")):
        return True
    if re.search(r"[,:;·ㆍ(\[\{\"'“‘-]$", text):
        return True
    if len(text) < 120:
        return True
    return False


def ai_summary_is_weak(value: str | None) -> bool:
    text = str(value or "").strip()
    if not text:
        return True
    if len(text) < 180:
        return True
    if any(token in text for token in ("메타데이터", "참고용", "정보 없음", "AI")):
        return True
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return len(lines) < 4


def cover_is_weak(value: str | None) -> bool:
    text = str(value or "").strip()
    if not text:
        return True
    lowered = text.lower()
    return (
        "?type=m1" in lowered
        or "/cover200/" in lowered
        or lowered.endswith("-s.jpg")
        or lowered.endswith("-m.jpg")
    )


def main() -> None:
    args = parse_args()
    engine.echo = False
    db = SessionLocal()
    try:
        query = db.query(Book.id)
        if args.only_low_quality:
            query = query.filter(
                or_(
                    Book.cover_image.is_(None),
                    Book.cover_image.ilike("%?type=m1%"),
                    Book.cover_image.ilike("%/cover200/%"),
                    Book.cover_image.ilike("%-s.jpg"),
                    Book.cover_image.ilike("%-m.jpg"),
                    Book.description.is_(None),
                    func.length(Book.description) < 120,
                    Book.description.ilike("%..."),
                    Book.description.ilike("%…"),
                    Book.published_date.is_(None),
                    Book.price.is_(None),
                )
            )
        if args.popular_first:
            query = query.order_by(
                Book.is_popular.desc(),
                Book.click_count.desc(),
                Book.purchase_count.desc(),
                Book.review_count.desc(),
                Book.rating.desc(),
                Book.id.asc(),
            )
        else:
            query = query.order_by(Book.id.asc())
        if args.offset and args.offset > 0:
            query = query.offset(args.offset)
        if args.limit and args.limit > 0:
            query = query.limit(args.limit)
        book_ids = [book_id for (book_id,) in query.all()]
        print(
            f"start total={len(book_ids)} batch_size={max(1, args.batch_size)} refresh_ai={bool(args.refresh_ai)} only_low_quality={bool(args.only_low_quality)}",
            flush=True,
        )

        processed = 0
        metadata_updated = 0
        ai_updated = 0

        for index, book_id in enumerate(book_ids, start=1):
            book = db.query(Book).filter(Book.id == book_id).first()
            if book is None:
                continue

            if args.only_low_quality:
                if not (
                    cover_is_weak(book.cover_image)
                    or description_is_weak(book.description)
                    or book.published_date is None
                    or book.price is None
                ):
                    processed += 1
                    continue

            changed = CommercialBookDataService.enrich_book_from_catalog(db, book)
            if changed:
                metadata_updated += 1

            if args.refresh_ai and description_is_weak(book.description) and BookAIEnrichmentService._can_enrich(book):
                description_summary, provider, model = BookAIEnrichmentService.enrich_book(book)
                book.ai_description_summary = description_summary
                book.ai_generated_at = datetime.utcnow()
                book.ai_provider = provider
                book.ai_model = model
                ai_updated += 1

            processed += 1
            if processed % 10 == 0:
                print(
                    f"progress processed={processed}/{len(book_ids)} metadata_updated={metadata_updated} ai_updated={ai_updated}",
                    flush=True,
                )
            if processed % max(1, args.batch_size) == 0:
                db.commit()
                print(
                    f"processed={processed}/{len(book_ids)} metadata_updated={metadata_updated} ai_updated={ai_updated}",
                    flush=True,
                )

        db.commit()
        print(
            f"done processed={processed} metadata_updated={metadata_updated} ai_updated={ai_updated}",
            flush=True,
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
