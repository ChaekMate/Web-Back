import sys
from pathlib import Path


backend_dir = Path(__file__).parent.parent
sys.path.insert(0, str(backend_dir))

from app.core.database import SessionLocal
from app.models.book import Book
import random

def update_age_groups():
    db = SessionLocal()
    
    try:
        books = db.query(Book).all()
        
        for book in books:
            if not book.age_group:
                # 테마 기반으로 연령대 자동 할당
                theme = book.theme
                
                if theme == "work":
                    book.age_group = random.choice(["20s", "30s", "40s"])
                elif theme == "healing":
                    book.age_group = random.choice(["20s", "30s", "40s", "50s"])
                elif theme == "growth":
                    book.age_group = random.choice(["20s", "30s"])
                elif theme == "goals":
                    book.age_group = random.choice(["20s", "30s", "40s"])
                else:
                    book.age_group = random.choice(["20s", "30s", "40s", "50s"])
        
        db.commit()
        print(f"✅ {len(books)}권의 연령대 정보 업데이트 완료")
        
    except Exception as e:
        print(f"❌ 에러: {e}")
        db.rollback()
    finally:
        db.close()

if __name__ == "__main__":
    update_age_groups()