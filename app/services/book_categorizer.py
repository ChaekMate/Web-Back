import re
from typing import Dict


class BookCategorizer:
    """책 분류 시스템 - Theme(테마)와 Category(카테고리) 분리"""

    THEME_KEYWORDS = {
        "work": ["업무", "일", "비즈니스", "경영", "생산성", "효율", "직장", "커리어", "기술", "공학", "프로그래밍", "IT", "개발"],
        "healing": ["힐링", "위로", "휴식", "소설", "에세이", "감성", "스트레스", "치유", "평온", "여행", "사랑"],
        "growth": ["성장", "인문", "철학", "역사", "과학", "심리", "배움", "지식", "교양", "사회", "종교"],
        "goals": ["목표", "성공", "달성", "습관", "동기부여", "실천", "변화", "자기계발", "리더십", "시간관리"],
    }

    CATEGORY_KEYWORDS = {
        "소설": ["소설", "장편", "단편", "연작", "추리", "미스터리", "로맨스", "판타지", "sf", "스릴러", "무협", "희곡", "시집"],
        "에세이": ["에세이", "산문", "수필", "여행기", "기행문", "칼럼", "에세이집", "일상 기록", "서간문"],
        "자기계발": ["자기계발", "성공", "습관", "동기부여", "리더십", "시간관리", "목표", "자존감", "집중", "커리어"],
        "경제경영": ["경제", "경영", "비즈니스", "재테크", "투자", "주식", "부동산", "마케팅", "창업", "금융", "회계"],
        "인문": ["인문", "철학", "문화", "심리", "언어", "사상", "교양", "문명", "인류학"],
        "과학": ["과학", "물리", "화학", "생물", "수학", "의학", "천문", "통계", "자연과학"],
        "예술": ["예술", "디자인", "미술", "음악", "영화", "건축미학", "사진", "공예", "예술사"],
        "역사": ["역사", "한국사", "세계사", "문화사", "전쟁사", "조선사", "근현대사"],
        "종교": ["종교", "불교", "기독교", "성경", "신학", "영성", "신앙", "명상"],
        "사회과학": ["사회", "정치", "행정", "정책", "교육", "법", "사회학", "국제관계", "사회복지", "언론", "도시정책"],
        "기술공학": ["기술", "공학", "컴퓨터", "프로그래밍", "개발", "IT", "인공지능", "ai", "데이터", "건축", "도시계획", "토목", "기계", "전자"],
    }

    STRONG_TITLE_PATTERNS = [
        (r"(장편|단편|연작)?소설", "소설", 8),
        (r"(에세이|산문집|수필집)", "에세이", 8),
        (r"(자기계발|리더십|시간관리|성공학)", "자기계발", 8),
        (r"(경제학|경영학|비즈니스|재테크|투자론)", "경제경영", 8),
        (r"(인문학|철학|심리학|언어학)", "인문", 8),
        (r"(과학|물리|화학|생물|수학|의학)", "과학", 8),
        (r"(예술|디자인|미술|음악|영화)", "예술", 8),
        (r"(역사|한국사|세계사|문화사)", "역사", 8),
        (r"(종교|불교|기독교|성경|신학)", "종교", 8),
        (r"(사회학|정치학|행정학|법학|교육학|사회복지학)", "사회과학", 8),
        (r"(공학|컴퓨터|프로그래밍|도시계획론|도시계획|건축|토목|전자공학)", "기술공학", 8),
    ]

    ACADEMIC_INDICATORS = [
        "개론", "입문", "총론", "각론", "이론", "실무", "해설", "문제집", "수험", "기출",
        "교재", "교과서", "워크북", "연습", "연구", "개정판", "요강", "계획론", "정책론", "통계", "분석",
    ]

    CATEGORY_THEME_FALLBACK = {
        "소설": "healing",
        "에세이": "healing",
        "자기계발": "goals",
        "경제경영": "work",
        "인문": "growth",
        "과학": "growth",
        "예술": "healing",
        "역사": "growth",
        "종교": "growth",
        "사회과학": "growth",
        "기술공학": "work",
    }

    @staticmethod
    def _normalize(text: str) -> str:
        return re.sub(r"\s+", " ", str(text or "").strip()).lower()

    @classmethod
    def categorize_theme(cls, title: str, description: str = "", category: str = "") -> str:
        text = cls._normalize(f"{title} {description} {category}")
        scores = {}

        for theme, keywords in cls.THEME_KEYWORDS.items():
            score = sum(1 for keyword in keywords if keyword.lower() in text)
            if score > 0:
                scores[theme] = score

        if scores:
            return max(scores, key=scores.get)

        category_theme = cls.CATEGORY_THEME_FALLBACK.get(category)
        if category_theme:
            return category_theme

        return "growth"

    @classmethod
    def categorize_category(cls, title: str, description: str = "", publisher: str = "") -> str:
        title_text = cls._normalize(title)
        text = cls._normalize(f"{title} {description} {publisher}")
        scores: Dict[str, int] = {category: 0 for category in cls.CATEGORY_KEYWORDS}

        for pattern, category, weight in cls.STRONG_TITLE_PATTERNS:
            if re.search(pattern, title_text, flags=re.IGNORECASE):
                scores[category] += weight

        for category, keywords in cls.CATEGORY_KEYWORDS.items():
            for keyword in keywords:
                normalized_keyword = keyword.lower()
                if normalized_keyword in title_text:
                    scores[category] += 4
                elif normalized_keyword in text:
                    scores[category] += 1

        if any(indicator in text for indicator in cls.ACADEMIC_INDICATORS):
            scores["소설"] -= 6
            scores["에세이"] -= 4

        if any(keyword in text for keyword in ["도시계획", "건축", "토목", "설계", "인공지능", "프로그래밍", "컴퓨터", "데이터"]):
            scores["기술공학"] += 5
        if any(keyword in text for keyword in ["정치", "행정", "정책", "교육", "법", "사회복지", "국제관계"]):
            scores["사회과학"] += 5
        if any(keyword in text for keyword in ["한국사", "세계사", "문화사", "전쟁사", "근현대사"]):
            scores["역사"] += 5
        if any(keyword in text for keyword in ["미술", "음악", "영화", "디자인", "사진"]):
            scores["예술"] += 4

        best_category = max(scores, key=scores.get)
        if scores[best_category] > 0:
            return best_category

        inferred_theme = cls.categorize_theme(title, description)
        return {
            "work": "경제경영",
            "healing": "에세이",
            "growth": "인문",
            "goals": "자기계발",
        }.get(inferred_theme, "인문")

    @classmethod
    def categorize_both(cls, title: str, description: str = "", publisher: str = "") -> Dict[str, str]:
        category = cls.categorize_category(title, description, publisher)
        theme = cls.categorize_theme(title, description, category)
        return {"theme": theme, "category": category}
