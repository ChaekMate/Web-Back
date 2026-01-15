"""
도서 비즈니스 로직
"""

from sqlalchemy.orm import Session
from sqlalchemy import or_, func
from typing import List, Optional
from app.models.book import Book


class BookService:
    """도서 관련 비즈니스 로직"""
    
    @staticmethod
    def get_popular_books(db: Session, limit: int = 10) -> List[Book]:
        """
        인기 도서 조회
        
        Args:
            db: 데이터베이스 세션
            limit: 조회할 도서 개수 (기본값: 10)
            
        Returns:
            인기 도서 목록
        """
        return db.query(Book)\
            .filter(Book.is_popular == True)\
            .order_by(Book.rating.desc())\
            .limit(limit)\
            .all()
    
    @staticmethod
    def get_new_books(db: Session, limit: int = 20, offset: int = 0) -> List[Book]:
        """
        신간 도서 조회
        - id 기준 최신순 정렬 (최근 추가된 도서)
        
        Args:
            db: 데이터베이스 세션
            limit: 조회할 도서 개수 (기본값: 20)
            offset: 건너뛸 개수 (기본값: 0)
            
        Returns:
            신간 도서 목록
        """
        return db.query(Book)\
            .order_by(Book.id.desc())\
            .offset(offset)\
            .limit(limit)\
            .all()
    
    @staticmethod
    def get_theme_books(db: Session, theme: str, limit: int = 6) -> List[Book]:
        """
        테마별 도서 조회
        
        Args:
            db: 데이터베이스 세션
            theme: 테마 (work, healing, growth)
            limit: 조회할 도서 개수 (기본값: 6)
            
        Returns:
            테마별 도서 목록
        """
        return db.query(Book)\
            .filter(Book.theme == theme)\
            .order_by(Book.created_at.desc())\
            .limit(limit)\
            .all()
    
    @staticmethod
    def get_curator_picks(db: Session, limit: int = 6) -> List[Book]:
        """
        큐레이터 추천 도서 조회
        
        Args:
            db: 데이터베이스 세션
            limit: 조회할 도서 개수 (기본값: 6)
            
        Returns:
            큐레이터 추천 도서 목록
        """
        return db.query(Book)\
            .filter(Book.is_curator_pick == True)\
            .order_by(Book.rating.desc())\
            .limit(limit)\
            .all()
    
    @staticmethod
    def search_books(
        db: Session,
        query: str,
        limit: int = 20,
        offset: int = 0
    ) -> tuple[List[Book], int]:
        """
        도서 검색
        
        Args:
            db: 데이터베이스 세션
            query: 검색 키워드
            limit: 조회할 도서 개수 (기본값: 20)
            offset: 건너뛸 개수 (기본값: 0)
            
        Returns:
            (도서 목록, 전체 개수) 튜플
        """
        # 검색 쿼리 (대소문자 구분 없음)
        search_filter = or_(
            func.lower(Book.title).contains(query.lower()),
            func.lower(Book.author).contains(query.lower()),
            func.lower(Book.publisher).contains(query.lower())
        )
        
        # 전체 개수
        total = db.query(Book).filter(search_filter).count()
        
        # 검색 결과
        books = db.query(Book)\
            .filter(search_filter)\
            .order_by(Book.rating.desc())\
            .limit(limit)\
            .offset(offset)\
            .all()
        
        return books, total
    
    @staticmethod
    def get_book_by_id(db: Session, book_id: int) -> Optional[Book]:
        """
        ID로 도서 상세 조회
        
        Args:
            db: 데이터베이스 세션
            book_id: 도서 ID
            
        Returns:
            Book 객체 또는 None
        """
        return db.query(Book).filter(Book.id == book_id).first()
    
    @staticmethod
    def compare_books(db: Session, book_ids: List[int]) -> List[Book]:
        """
        도서 비교
        
        Args:
            db: 데이터베이스 세션
            book_ids: 비교할 도서 ID 리스트
            
        Returns:
            도서 목록 (존재하는 도서만)
        """
        books = db.query(Book).filter(Book.id.in_(book_ids)).all()
        
        # 요청한 순서대로 정렬
        book_dict = {book.id: book for book in books}
        return [book_dict[book_id] for book_id in book_ids if book_id in book_dict]
    
    @staticmethod
    def get_books_by_age(db: Session, age: str, limit: int = 4) -> List[Book]:
        """
        연령별 추천 도서 조회
        
        연령대별 테마 매핑:
        - 20s: growth (자기계발)
        - 30s: work (일과 성장)
        - 40s: healing (힐링과 위로)
        - 50s: healing (힐링과 위로)
        
        Args:
            db: 데이터베이스 세션
            age: 연령대 (20s, 30s, 40s, 50s)
            limit: 조회할 도서 개수 (기본값: 4)
        
        Returns:
            연령별 추천 도서 목록
        """
        # 연령대별 테마 매핑
        age_theme_map = {
            "20s": "growth",
            "30s": "work",
            "40s": "healing",
            "50s": "healing"
        }
        
        theme = age_theme_map.get(age)
        
        if not theme:
            return []
        
        return db.query(Book)\
            .filter(Book.theme == theme)\
            .order_by(Book.rating.desc())\
            .limit(limit)\
            .all()