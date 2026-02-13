import sys
from pathlib import Path

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from app.core.database import SessionLocal
from app.models.book import Book
from app.models.category import Category


CATEGORY_ALIASES = {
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
}

THEME_FALLBACK = {
    "work": ["경제", "경영", "자기계발"],
    "healing": ["소설", "에세이", "문학"],
    "growth": ["인문", "사회", "사회과학", "철학", "역사", "과학"],
    "goals": ["자기계발", "경제"],
}


def normalize(text: str) -> str:
    return (text or "").strip().lower()


def build_category_keyword_map(categories: list[Category]) -> dict[int, set[str]]:
    keyword_map: dict[int, set[str]] = {}
    for category in categories:
        keywords = {normalize(category.name)}
        for alias in CATEGORY_ALIASES.get(category.name, []):
            keywords.add(normalize(alias))
        keyword_map[category.id] = keywords
    return keyword_map


def main() -> None:
    db = SessionLocal()

    try:
        categories = db.query(Category).all()
        category_keyword_map = build_category_keyword_map(categories)
        category_name_to_id = {normalize(c.name): c.id for c in categories}

        books = db.query(Book).all()
        print(f"📚 대상 도서: {len(books)}권")

        updated = 0
        for book in books:
            text_blob = " ".join(
                [
                    normalize(book.category or ""),
                    normalize(book.title or ""),
                    normalize(book.description or ""),
                ]
            )

            best_id = None
            best_score = 0
            for category_id, keywords in category_keyword_map.items():
                score = sum(1 for kw in keywords if kw and kw in text_blob)
                if score > best_score:
                    best_score = score
                    best_id = category_id

            if best_id is None and book.theme:
                for fallback_name in THEME_FALLBACK.get(book.theme, []):
                    fallback_id = category_name_to_id.get(normalize(fallback_name))
                    if fallback_id:
                        best_id = fallback_id
                        break

            if best_id and book.category_id != best_id:
                book.category_id = best_id
                updated += 1

        db.commit()
        print(f"✅ category_id 업데이트: {updated}권")
    except Exception as e:
        db.rollback()
        print(f"❌ 실패: {e}")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
