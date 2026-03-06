"""
도서 조회 성능을 위한 인덱스 보강 스크립트.

기존 테이블에 대해 `CREATE INDEX IF NOT EXISTS`를 실행한다.
"""

from pathlib import Path
import sys

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from sqlalchemy import text  # noqa: E402

from app.core.database import engine  # noqa: E402


INDEX_QUERIES = [
    "CREATE INDEX IF NOT EXISTS idx_books_author ON books (author)",
    "CREATE INDEX IF NOT EXISTS idx_books_published_date ON books (published_date DESC)",
    "CREATE INDEX IF NOT EXISTS idx_books_updated_at ON books (updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_books_theme_published_date ON books (theme, published_date DESC)",
    "CREATE INDEX IF NOT EXISTS idx_books_rating_click ON books (rating DESC, click_count DESC)",
]


def ensure_book_indexes() -> None:
    print("🔧 books 테이블 인덱스 점검 시작")
    with engine.begin() as conn:
        for query in INDEX_QUERIES:
            conn.execute(text(query))
            print(f"  ✅ {query}")
    print("✅ books 인덱스 점검 완료")


if __name__ == "__main__":
    ensure_book_indexes()
