"""
도서 동기화 파이프라인 실행기.

순서:
1) 인덱스 보강
2) Naver 카탈로그 최신 동기화
3) AI 기반 추천 포인트 보강
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from scripts.ensure_book_indexes import ensure_book_indexes  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.services.book_ai_enrichment_service import BookAIEnrichmentService  # noqa: E402
from scripts.sync_books_incremental import run_sync  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="네이버 기반 도서 메타데이터 동기화 파이프라인")
    parser.add_argument("--target-total", type=int, default=5000)
    parser.add_argument("--page-size", type=int, default=20)
    parser.add_argument("--max-pages-per-query", type=int, default=2)
    parser.add_argument("--ai-limit", type=int, default=200)
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    print("🚀 도서 동기화 파이프라인 시작")
    ensure_book_indexes()
    run_sync(
        mode="refresh",
        target_total=max(0, int(args.target_total)),
        display=max(1, min(100, int(args.page_size))),
        max_pages_per_query=max(1, int(args.max_pages_per_query)),
        sleep_seconds=0.2,
        commit_batch=50,
    )

    db = SessionLocal()
    try:
        ai_result = BookAIEnrichmentService.enrich_missing_books(
            db=db,
            limit=max(1, int(args.ai_limit)),
        )
        print(f"🤖 AI 메타데이터 보강 완료: {ai_result}")
    finally:
        db.close()

    print("✅ 도서 동기화 파이프라인 종료")


if __name__ == "__main__":
    main()
