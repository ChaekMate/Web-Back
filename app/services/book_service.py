"""
도서 비즈니스 로직
"""

from sqlalchemy.orm import Session
from sqlalchemy import or_, func, case, desc
from typing import List, Optional, Tuple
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
    ) -> Tuple[List[Book], int]:
        """
        개선된 도서 검색 - 가중치 기반 정확도 순 정렬
        
        검색 우선순위:
        1. 제목 완전 일치 (가중치: 1000)
        2. 제목 시작 일치 (가중치: 500)
        3. 제목 포함 (가중치: 100)
        4. 저자 완전 일치 (가중치: 300)
        5. 저자 시작 일치 (가중치: 150)
        6. 저자 포함 (가중치: 50)
        7. 출판사 포함 (가중치: 10)
        8. 설명 포함 (가중치: 5)
        
        Args:
            db: 데이터베이스 세션
            query: 검색 키워드
            limit: 조회할 도서 개수 (기본값: 20)
            offset: 건너뛸 개수 (기본값: 0)
            
        Returns:
            (도서 목록, 전체 개수) 튜플
        """
        query_lower = query.lower().strip()
        
        # 공백으로 분리된 키워드들
        keywords = query_lower.split()
        
        # 기본 검색 필터 (OR 조건)
        search_filter = or_(
            func.lower(Book.title).contains(query_lower),
            func.lower(Book.author).contains(query_lower),
            func.lower(Book.publisher).contains(query_lower),
            func.lower(Book.description).contains(query_lower)
        )
        
        # 가중치 계산 (relevance score)
        relevance_score = case(
            # 제목 완전 일치 (최우선)
            (func.lower(Book.title) == query_lower, 1000),
            # 제목이 검색어로 시작
            (func.lower(Book.title).startswith(query_lower), 500),
            # 제목에 검색어 포함
            (func.lower(Book.title).contains(query_lower), 100),
            # 저자 완전 일치
            (func.lower(Book.author) == query_lower, 300),
            # 저자가 검색어로 시작
            (func.lower(Book.author).startswith(query_lower), 150),
            # 저자에 검색어 포함
            (func.lower(Book.author).contains(query_lower), 50),
            # 출판사에 검색어 포함
            (func.lower(Book.publisher).contains(query_lower), 10),
            # 설명에 검색어 포함
            (func.lower(Book.description).contains(query_lower), 5),
            # 기타
            else_=1
        )
        
        # 여러 키워드가 모두 포함된 경우 추가 가산점
        keyword_bonus = 0
        if len(keywords) > 1:
            for keyword in keywords:
                keyword_bonus += case(
                    (func.lower(Book.title).contains(keyword), 20),
                    (func.lower(Book.author).contains(keyword), 10),
                    else_=0
                )
        
        # 최종 정렬 점수 = relevance_score + keyword_bonus + rating
        final_score = relevance_score + keyword_bonus + (Book.rating * 2)
        
        # 전체 개수
        total = db.query(Book).filter(search_filter).count()
        
        # 검색 결과 (relevance 기준 정렬)
        books = db.query(Book)\
            .filter(search_filter)\
            .order_by(desc(final_score))\
            .limit(limit)\
            .offset(offset)\
            .all()
        
        # 디버깅 로그
        print(f"🔍 검색어: '{query}' ({len(keywords)}개 키워드)")
        print(f"📊 검색 결과: {len(books)}건 / 전체 {total}건")
        if books:
            print(f"🥇 1순위: {books[0].title} (저자: {books[0].author})")
        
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