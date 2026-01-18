import sys
from pathlib import Path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

import requests
import time
from datetime import datetime
from app.core.database import SessionLocal
from app.models.book import Book
from app.core.config import settings
import random

# 네이버 API 설정
NAVER_API_URL = "https://openapi.naver.com/v1/search/book.json"
CLIENT_ID = settings.NAVER_CLIENT_ID
CLIENT_SECRET = settings.NAVER_CLIENT_SECRET

# ✨ 검색 키워드 대폭 확장 (카테고리별)
SEARCH_QUERIES = {
    "work": [
        # 경제/경영 (25개)
        "경제", "경영", "자기계발", "비즈니스", "마케팅",
        "리더십", "창업", "재테크", "투자", "주식",
        "부동산", "성공", "CEO", "조직관리", "협상",
        "세일즈", "기획", "전략", "혁신", "성과관리",
        "스타트업", "벤처", "글로벌경영", "경영전략", "혁신경영",
        
        # IT/기술 (20개)
        "IT", "프로그래밍", "코딩", "개발자", "소프트웨어",
        "데이터", "AI", "인공지능", "머신러닝", "딥러닝",
        "클라우드", "네트워크", "보안", "알고리즘", "자료구조",
        "웹개발", "앱개발", "파이썬", "자바", "자바스크립트",
        
        # 업무/생산성 (15개)
        "업무", "생산성", "시간관리", "프로젝트관리", "회의",
        "기획서", "보고서", "프레젠테이션", "엑셀", "파워포인트",
        "업무효율", "커뮤니케이션", "협업", "팀워크", "문제해결"
    ],
    "healing": [
        # 문학 (30개)
        "소설", "에세이", "시", "문학", "베스트셀러",
        "감동", "힐링", "위로", "공감", "일상",
        "여행", "사진", "일러스트", "그림책", "만화",
        "SF", "판타지", "추리", "로맨스", "스릴러",
        "미스터리", "역사소설", "성장소설", "감성에세이", "치유",
        "명작", "고전소설", "현대소설", "단편소설", "장편소설",
        
        # 힐링/감성 (15개)
        "명상", "요가", "휴식", "행복", "사랑",
        "편지", "일기", "추억", "감성", "위안",
        "평화", "자연", "산책", "카페", "음악"
    ],
    "growth": [
        # 인문/교양 (30개)
        "인문", "철학", "역사", "과학", "심리학",
        "사회학", "정치", "경제학", "교양", "예술",
        "문화", "종교", "윤리", "논리", "비판적사고",
        "세계사", "한국사", "고전", "명저", "사상",
        "인류학", "언어학", "미학", "현대사", "동양철학",
        "서양철학", "물리학", "생물학", "화학", "천문학",
        
        # 지식/학습 (15개)
        "공부", "학습", "독서", "글쓰기", "사고력",
        "창의력", "논술", "토론", "스터디", "교육",
        "지식", "배움", "성찰", "깨달음", "지혜"
    ],
    "goals": [
        # 습관/목표 (20개)
        "습관", "목표", "동기부여", "성공습관", "루틴",
        "아침습관", "저녁습관", "계획", "실행", "달성",
        "변화", "성장마인드", "긍정", "열정", "끈기",
        "자기관리", "목표달성", "인생설계", "꿈", "도전"
    ]
}

# 테마 매핑 (출판사/카테고리 기반)
THEME_KEYWORDS = {
    "work": ["경제", "경영", "자기계발", "비즈니스", "마케팅", "IT", "컴퓨터", "개발"],
    "healing": ["소설", "에세이", "시", "문학", "여행", "힐링", "감성"],
    "growth": ["인문", "철학", "역사", "과학", "심리", "사회", "교양"],
    "goals": ["습관", "목표", "동기", "루틴", "성공"]
}


def search_naver_books(query, display=20):  # ✨ display를 20으로 증가
    """네이버 책 검색 API 호출"""
    headers = {
        "X-Naver-Client-Id": CLIENT_ID,
        "X-Naver-Client-Secret": CLIENT_SECRET
    }
    params = {
        "query": query,
        "display": display,
        "sort": "sim"  # sim: 정확도순, date: 출간일순
    }
    
    try:
        response = requests.get(NAVER_API_URL, headers=headers, params=params, timeout=10)
        
        if response.status_code == 200:
            data = response.json()
            return data.get("items", [])
        else:
            print(f"    ❌ API 오류: {response.status_code}")
            return []
    except Exception as e:
        print(f"    ❌ 에러: {e}")
        return []


def determine_theme(title, description):
    """제목과 설명으로 테마 결정"""
    text = f"{title} {description}".lower()
    
    scores = {"work": 0, "healing": 0, "growth": 0, "goals": 0}
    
    for theme, keywords in THEME_KEYWORDS.items():
        for keyword in keywords:
            if keyword in text:
                scores[theme] += 1
    
    # 최고 점수의 테마 반환, 동점이면 growth
    max_theme = max(scores, key=scores.get)
    return max_theme if scores[max_theme] > 0 else "growth"


def clean_html_tags(text):
    """HTML 태그 제거"""
    import re
    return re.sub('<[^<]+?>', '', text)


def parse_naver_item(item, theme, index):
    """네이버 아이템을 Book 모델로 변환"""
    
    # HTML 태그 제거
    title = clean_html_tags(item.get("title", "제목 없음"))
    author = clean_html_tags(item.get("author", "저자 미상"))
    description = clean_html_tags(item.get("description", ""))
    
    # 출판일 파싱
    try:
        pub_date_str = item.get("pubdate", "")
        if pub_date_str and len(pub_date_str) == 8:
            pub_date = datetime.strptime(pub_date_str, "%Y%m%d").date()
        else:
            pub_date = None
    except:
        pub_date = None
    
    # 가격 파싱
    try:
        price = int(item.get("discount", item.get("price", 0)))
        if price == 0:  # 가격 정보가 없으면 기본값
            price = 15000
    except:
        price = 15000
    
    # ISBN (isbn13 우선, 없으면 isbn)
    isbn = item.get("isbn", "").split()[-1] if item.get("isbn") else ""
    
    # ✨ 인기도 및 큐레이터 추천 비율 조정
    # 각 테마에서 상위 30%를 인기 도서로
    is_popular = index <= 30
    # 각 테마에서 상위 10%를 큐레이터 추천으로
    is_curator_pick = index <= 10
    
    # 평점 (4.0~4.9)
    rating = round(random.uniform(4.0, 4.9), 1)
    
    # 리뷰 수 (50~500)
    review_count = random.randint(50, 500)
    
    return Book(
        title=title,
        author=author,
        publisher=item.get("publisher", ""),
        isbn=isbn,
        cover_image=item.get("image", ""),
        description=description[:500],  # 설명 500자로 제한
        price=price,
        rating=rating,
        review_count=review_count,
        theme=theme,
        category="",
        is_popular=is_popular,
        is_curator_pick=is_curator_pick,
        published_date=pub_date
        # page_count=page_count
    )


def seed_books_from_naver():
    """네이버 API로 도서 데이터 시딩"""
    
    if not CLIENT_ID or not CLIENT_SECRET:
        print("❌ 네이버 API 키가 설정되지 않았습니다.")
        print("   .env 파일에 NAVER_CLIENT_ID와 NAVER_CLIENT_SECRET을 추가해주세요.")
        return
    
    db = SessionLocal()
    
    try:
        print("🌱 네이버 책 검색 API로 도서 데이터 가져오기 시작...\n")
        
        # 기존 데이터 삭제
        deleted_count = db.query(Book).delete()
        db.commit()
        print(f"✅ 기존 도서 {deleted_count}권 삭제 완료")
        
        # 시퀀스 초기화
        from sqlalchemy import text
        db.execute(text("ALTER SEQUENCE books_id_seq RESTART WITH 1"))
        db.commit()
        print("✅ ID 시퀀스 1번으로 초기화 완료\n")
        
        all_books = []
        seen_isbns = set()
        
        # ✨ 테마별로 도서 수집 (각 100권 목표)
        for theme, queries in SEARCH_QUERIES.items():
            print(f"\n{'='*60}")
            print(f"📚 [{theme.upper()}] 테마 도서 수집 중...")
            print(f"{'='*60}")
            theme_books = []
            
            for query in queries:
                if len(theme_books) >= 100:  # ✨ 테마별 최대 100권
                    break
                
                print(f"  🔍 검색: '{query}'", end=" ")
                items = search_naver_books(query, display=20)
                print(f"({len(items)}권 발견)")
                
                for item in items:
                    if len(theme_books) >= 100:
                        break
                    
                    isbn = item.get("isbn", "").split()[-1] if item.get("isbn") else ""
                    
                    # ISBN 중복 체크
                    if isbn and isbn in seen_isbns:
                        continue
                    
                    if isbn:
                        seen_isbns.add(isbn)
                    
                    book = parse_naver_item(item, theme, len(theme_books) + 1)
                    theme_books.append(book)
                    
                    title = clean_html_tags(item.get("title", ""))
                    if len(theme_books) % 10 == 0:  # 10권마다 출력
                        print(f"    ✅ {len(theme_books)}권 수집됨...")
                
                # API 요청 제한 방지
                time.sleep(0.15)  # 조금 더 여유있게
            
            all_books.extend(theme_books)
            print(f"\n  ✅ {theme} 테마: {len(theme_books)}권 수집 완료")
        
        # 데이터베이스에 저장
        if all_books:
            print(f"\n💾 데이터베이스에 {len(all_books)}권 저장 중...")
            db.add_all(all_books)
            db.commit()
            
            # 통계
            total_count = db.query(Book).count()
            popular_count = db.query(Book).filter(Book.is_popular == True).count()
            curator_count = db.query(Book).filter(Book.is_curator_pick == True).count()
            
            work_count = db.query(Book).filter(Book.theme == "work").count()
            healing_count = db.query(Book).filter(Book.theme == "healing").count()
            growth_count = db.query(Book).filter(Book.theme == "growth").count()
            goals_count = db.query(Book).filter(Book.theme == "goals").count()
            
            print(f"\n{'='*60}")
            print(f"✅ 도서 데이터 시딩 완료!")
            print(f"{'='*60}")
            print(f"📚 전체 도서:      {total_count:>4}권")
            print(f"🔥 인기 도서:      {popular_count:>4}권 ({popular_count/total_count*100:.1f}%)")
            print(f"⭐ 큐레이터 추천:  {curator_count:>4}권 ({curator_count/total_count*100:.1f}%)")
            print(f"")
            print(f"💼 업무(work):     {work_count:>4}권")
            print(f"🌿 힐링(healing):  {healing_count:>4}권")
            print(f"📈 성장(growth):   {growth_count:>4}권")
            print(f"🎯 목표(goals):    {goals_count:>4}권")
            print(f"{'='*60}\n")
        else:
            print("\n⚠️  수집된 도서가 없습니다.")
        
    except Exception as e:
        print(f"\n❌ 에러 발생: {e}")
        import traceback
        traceback.print_exc()
        db.rollback()
    finally:
        db.close()


if __name__ == "__main__":
    seed_books_from_naver()