from typing import Optional, Dict, List

class BookCategorizer:
    """책 분류 시스템 - Theme(테마)와 Category(카테고리) 분리"""
    
    # 테마 분류 (기존 - 감성/목적 기반)
    THEME_KEYWORDS = {
        "work": ["업무", "일", "비즈니스", "경영", "자기계발", "생산성", "효율", "직장", "커리어"],
        "healing": ["힐링", "위로", "휴식", "소설", "에세이", "감성", "스트레스", "치유", "평온"],
        "growth": ["성장", "인문", "철학", "역사", "과학", "심리", "배움", "지식", "교양"],
        "goals": ["목표", "성공", "달성", "습관", "동기부여", "실천", "변화"]
    }
    
    # 상세 카테고리 분류 (새로 추가 - 장르/분야 기반)
    CATEGORY_KEYWORDS = {
        "novel": ["소설", "장편", "단편", "추리", "미스터리", "로맨스", "판타지", "SF", "스릴러", "무협"],
        "essay": ["에세이", "산문", "수필", "일상", "여행기", "기행문", "칼럼", "에세이집"],
        "self-improvement": ["자기계발", "성공", "습관", "동기부여", "리더십", "시간관리", "목표", "자존감", "긍정"],
        "economics": ["경제", "경영", "비즈니스", "재테크", "투자", "주식", "부동산", "마케팅", "창업", "금융"],
        "humanities": ["인문", "철학", "역사", "문화", "사회", "예술", "정치", "종교", "교양"],
        "science": ["과학", "물리", "화학", "생물", "수학", "기술", "IT", "공학", "의학", "천문"],
        "children": ["아동", "어린이", "유아", "그림책", "동화", "청소년", "학습"],
        "comic": ["만화", "웹툰", "코믹", "그래픽노블", "라이트노벨"]
    }
    
    @classmethod
    def categorize_theme(cls, title: str, description: str = "") -> str:
        """
        테마 분류 (감성/목적 기반)
        Returns: work, healing, growth, goals 중 하나
        """
        text = f"{title} {description}".lower()
        
        scores = {}
        for theme, keywords in cls.THEME_KEYWORDS.items():
            score = sum(1 for keyword in keywords if keyword in text)
            if score > 0:
                scores[theme] = score
        
        if scores:
            return max(scores, key=scores.get)
        
        return "growth"  # 기본값
    
    @classmethod
    def categorize_category(cls, title: str, description: str = "", publisher: str = "") -> str:
        """
        상세 카테고리 분류 (장르/분야 기반)
        Returns: novel, essay, self-improvement, economics, humanities, science, children, comic 중 하나
        """
        text = f"{title} {description} {publisher}".lower()
        
        scores = {}
        for category, keywords in cls.CATEGORY_KEYWORDS.items():
            score = sum(1 for keyword in keywords if keyword in text)
            if score > 0:
                scores[category] = score
        
        if scores:
            return max(scores, key=scores.get)
        
        # 기본값: theme 기반으로 추정
        theme = cls.categorize_theme(title, description)
        default_mapping = {
            "work": "self-improvement",
            "healing": "essay",
            "growth": "humanities",
            "goals": "self-improvement"
        }
        return default_mapping.get(theme, "humanities")
    
    @classmethod
    def categorize_both(cls, title: str, description: str = "", publisher: str = "") -> Dict[str, str]:
        """
        테마와 카테고리 둘 다 반환
        Returns: {"theme": "work", "category": "self-improvement"}
        """
        theme = cls.categorize_theme(title, description)
        category = cls.categorize_category(title, description, publisher)
        
        return {
            "theme": theme,
            "category": category
        }


# 사용 예시
if __name__ == "__main__":
    categorizer = BookCategorizer()
    
    test_books = [
        ("미움받을 용기", "자기계발 철학 에세이"),
        ("해리포터와 마법사의 돌", "판타지 소설"),
        ("주식투자 무작정 따라하기", "재테크 입문서"),
        ("사피엔스", "인류 역사 인문학"),
        ("아몬드", "소년의 성장 소설"),
    ]
    
    print("📚 도서 분류 테스트\n")
    for title, desc in test_books:
        result = categorizer.categorize_both(title, desc)
        print(f"{title}")
        print(f"  → Theme: {result['theme']}")
        print(f"  → Category: {result['category']}\n")