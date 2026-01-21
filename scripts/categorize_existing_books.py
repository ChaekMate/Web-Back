# scripts/categorize_existing_books.py

import sys
from pathlib import Path

# ✨ 프로젝트 루트 경로를 Python path에 추가
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from app.core.database import SessionLocal
from app.models.book import Book
from app.services.book_categorizer import BookCategorizer

def categorize_all_books():
    """기존 책들에 theme과 category 할당"""
    db = SessionLocal()
    categorizer = BookCategorizer()
    
    try:
        books = db.query(Book).all()
        print(f"📚 총 {len(books)}권의 책을 분류합니다...\n")
        
        updated_count = 0
        for book in books:
            result = categorizer.categorize_both(
                title=book.title,
                description=book.description or "",
                publisher=book.publisher or ""
            )
            
            # theme이 없으면 할당
            if not book.theme:
                book.theme = result["theme"]
            
            # category가 없으면 할당
            if not book.category:
                book.category = result["category"]
            
            updated_count += 1
            
            if updated_count % 20 == 0:
                print(f"처리 중... {updated_count}/{len(books)}")
        
        db.commit()
        print(f"\n✅ 완료! {updated_count}권의 책을 분류했습니다.\n")
        
        # 통계 출력
        from sqlalchemy import func
        
        print("📊 Theme 통계:")
        theme_stats = db.query(Book.theme, func.count(Book.id)).group_by(Book.theme).all()
        for theme, count in theme_stats:
            print(f"  - {theme}: {count}권")
        
        print("\n📊 Category 통계:")
        category_stats = db.query(Book.category, func.count(Book.id)).group_by(Book.category).all()
        for category, count in category_stats:
            print(f"  - {category}: {count}권")
            
    except Exception as e:
        print(f"❌ 에러 발생: {e}")
        import traceback
        traceback.print_exc()
        db.rollback()
    finally:
        db.close()

if __name__ == "__main__":
    categorize_all_books()