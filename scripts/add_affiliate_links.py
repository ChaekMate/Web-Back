import sys
from pathlib import Path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from app.core.database import SessionLocal
from app.models.book import Book
from app.services.affiliate_service import AffiliateService


def add_affiliate_links():
    """모든 도서에 제휴 링크 추가"""
    db = SessionLocal()
    
    try:
        books = db.query(Book).all()
        print(f"총 {len(books)}권의 도서에 제휴 링크 생성 중...\n")
        
        for i, book in enumerate(books, 1):
            # 쿠팡 링크
            book.coupang_link = AffiliateService.generate_coupang_link(
                book.title, 
                book.author, 
                book.isbn
            )
            
            # 알라딘 링크 (ISBN 있을 때만)
            book.aladin_link = AffiliateService.generate_aladin_link(book.isbn)
            
            # 예스24 링크
            book.yes24_link = AffiliateService.generate_yes24_link(book.title)
            
            # 교보문고 링크
            book.kyobo_link = AffiliateService.generate_kyobo_link(book.title)
            
            if i % 50 == 0:
                print(f"  {i}권 처리 완료...")
        
        db.commit()
        print(f"\n✅ 총 {len(books)}권의 도서에 제휴 링크 추가 완료!")
        
    except Exception as e:
        print(f"❌ 에러: {e}")
        import traceback
        traceback.print_exc()
        db.rollback()
    finally:
        db.close()


if __name__ == "__main__":
    add_affiliate_links()