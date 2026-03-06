"""
도서 동기화 파이프라인 실행기.

순서:
1) 인덱스 보강
2) 네이버 증분 동기화(refresh/backfill)
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from scripts.ensure_book_indexes import ensure_book_indexes  # noqa: E402
from scripts.sync_books_incremental import run_sync  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="도서 동기화 파이프라인")
    parser.add_argument("--mode", choices=["refresh", "backfill"], default="refresh")
    parser.add_argument("--target-total", type=int, default=None)
    parser.add_argument("--display", type=int, default=100)
    parser.add_argument("--max-pages-per-query", type=int, default=2)
    parser.add_argument("--sleep-seconds", type=float, default=0.2)
    parser.add_argument("--commit-batch", type=int, default=200)
    return parser.parse_args()


def main() -> None:
    args = parse_args()

    print("🚀 도서 동기화 파이프라인 시작")
    ensure_book_indexes()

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
        max_pages_per_query=max(1, int(max_pages_per_query)),
        sleep_seconds=max(0.0, float(args.sleep_seconds)),
        commit_batch=max(1, int(args.commit_batch)),
    )
    print("✅ 도서 동기화 파이프라인 종료")


if __name__ == "__main__":
    main()
