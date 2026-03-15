import sys
from pathlib import Path

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from app.core.database import SessionLocal
from app.models.book import Book
from app.models.category import Category
from app.services.book_categorizer import BookCategorizer


CATEGORY_ID_TARGETS = {
    "소설": "소설",
    "에세이": "인문",
    "자기계발": "자기계발",
    "경제경영": "경제경영",
    "인문": "인문",
    "과학": "과학",
    "예술": "예술",
    "역사": "역사",
    "종교": "종교",
    "사회과학": "사회과학",
    "기술공학": "기술공학",
}


def normalize(text: str) -> str:
    return (text or "").strip().lower()


def main() -> None:
    db = SessionLocal()

    try:
        categories = db.query(Category).all()
        category_name_to_id = {normalize(c.name): c.id for c in categories}

        books = db.query(Book).all()
        print(f"📚 대상 도서: {len(books)}권")

        updated = 0
        for book in books:
            categorized = BookCategorizer.categorize_both(
                title=book.title or "",
                description=book.description or "",
                publisher=book.publisher or "",
            )

            category_name = categorized["category"]
            theme_name = categorized["theme"]
            category_id = category_name_to_id.get(normalize(CATEGORY_ID_TARGETS.get(category_name, "")))

            changed = False
            if book.theme != theme_name:
                book.theme = theme_name
                changed = True

            if book.category != category_name:
                book.category = category_name
                changed = True

            if book.category_id != category_id:
                book.category_id = category_id
                changed = True

            if changed:
                updated += 1

        db.commit()
        print(f"✅ 카테고리/테마 재분류 완료: {updated}권")
    except Exception as e:
        db.rollback()
        print(f"❌ 실패: {e}")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
