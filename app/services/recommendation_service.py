"""
AI 추천 비즈니스 로직
"""

from datetime import datetime, timedelta
from sqlalchemy import or_, func
from sqlalchemy.orm import Session
from typing import List, Tuple, Optional
from app.models.book import Book
from app.models.recommendation_history import RecommendationHistory
from app.models.recommendation_failure_case import RecommendationFailureCase
from app.models.user import User
import re


class RecommendationService:
    """AI 추천 관련 비즈니스 로직"""

    RECENT_BESTSELLER_WINDOW_DAYS = 90
    
    # 키워드 매핑
    KEYWORD_MAPPING = {
        "업무": "work",
        "이슈": "work",
        "트렌드": "work",
        "시사": "work",
        "뉴스": "work",
        "현안": "work",
        "비즈니스": "work",
        "경영": "work",
        "자기계발": "work",
        "생산성": "work",
        "효율": "work",
        "힐링": "healing",
        "위로": "healing",
        "휴식": "healing",
        "소설": "healing",
        "에세이": "healing",
        "감성": "healing",
        "스트레스": "healing",
        "사랑": "healing",
        "연애": "healing",
        "로맨스": "healing",
        "이별": "healing",
        "관계": "healing",
        "외로움": "healing",
        "위안": "healing",
        "친구": "healing",
        "우정": "healing",
        "대인관계": "healing",
        "인간관계": "healing",
        "엄마": "healing",
        "어머니": "healing",
        "아버지": "healing",
        "부모": "healing",
        "가족": "healing",
        "모녀": "healing",
        "부녀": "healing",
        "육아": "healing",
        "양육": "healing",
        "성장": "growth",
        "인문": "growth",
        "사회": "growth",
        "정치": "growth",
        "경제": "growth",
        "기술": "growth",
        "인공지능": "growth",
        "ai": "growth",
        "철학": "growth",
        "역사": "growth",
        "과학": "growth",
        "심리": "growth",
        "배움": "growth"
    }

    INTENT_SYNONYMS = {
        "이슈": ["이슈", "트렌드", "시사", "뉴스", "현안", "사회", "정치", "경제", "기술", "ai", "인공지능"],
        "사랑": ["사랑", "연애", "로맨스", "설렘", "이별", "관계"],
        "관계": ["친구", "우정", "대인관계", "인간관계", "친밀감", "소통", "교우", "동료"],
        "가족": ["엄마", "어머니", "아빠", "아버지", "부모", "가족", "모녀", "모자", "부녀", "부자", "가정", "육아", "양육", "자식", "딸", "아들"],
        "위로": ["우울", "불안", "위로", "회복", "치유", "힐링", "외로움", "지침"],
        "성장": ["성장", "배움", "통찰", "변화", "발전"],
        "목표": ["목표", "습관", "동기", "성공", "루틴"],
        "업무": ["업무", "직장", "커리어", "생산성", "효율", "경영"],
    }

    CATEGORY_HINTS = {
        "이슈": {"humanities", "economics", "technology", "science", "history", "politics", "society"},
        "사랑": {"novel", "essay", "humanities"},
        "관계": {"essay", "novel", "humanities", "self-improvement"},
        "가족": {"essay", "novel", "humanities", "self-improvement"},
        "위로": {"essay", "novel", "humanities", "self-improvement"},
        "성장": {"self-improvement", "humanities", "science", "history", "philosophy"},
        "목표": {"self-improvement", "economics", "humanities"},
        "업무": {"self-improvement", "economics", "business", "technology"},
    }

    INTENT_THEME_PRIORITY = {
        "이슈": ["work", "growth", "goals"],
        "사랑": ["healing", "growth"],
        "관계": ["healing", "growth"],
        "가족": ["healing", "growth"],
        "위로": ["healing", "growth"],
        "성장": ["growth", "goals", "work"],
        "목표": ["goals", "work", "growth"],
        "업무": ["work", "goals", "growth"],
    }

    STOPWORDS = {
        "추천", "해줘", "해주세요", "좀", "책", "도서", "같은", "그런", "요즘", "지금",
        "너무", "많이", "있어", "하고", "싶은", "싶은데", "없을까", "뭐", "읽을까", "읽고",
        "읽기", "나는", "제가", "나", "제", "이럴", "때는", "최근", "대한", "관한",
    }

    RECOMMEND_ACTION_HINTS = [
        "추천", "추천해", "추천해줘", "추천해줘요", "추천해 주세요",
        "골라줘", "골라", "찾아줘",
        "읽을만한", "비슷한 책", "어울리는 책", "입문서", "베스트", "신간",
    ]

    RECOMMEND_DIRECT_PHRASES = [
        "책 추천", "도서 추천", "소설 추천", "에세이 추천", "추천 부탁",
        "더 추천", "추가 추천",
    ]

    BOOK_CONTEXT_HINTS = [
        "책", "도서", "소설", "에세이", "작품", "독서", "작가", "장르",
    ]

    CHAT_PRIORITY_HINTS = [
        "왜", "이유", "어떻게", "무슨 뜻", "의미", "설명", "정리", "요약",
        "어때", "느낌", "분위기", "안녕", "고마워", "감사",
    ]

    SMALLTALK_HINTS = [
        "안녕", "반가", "하이", "헬로", "고마워", "감사", "수고", "피곤", "힘들",
        "우울", "불안", "외롭", "요즘 어때", "기분", "얘기", "대화",
    ]

    CRISIS_CHAT_HINTS = [
        "죽을 뻔", "사고", "응급실", "패닉", "공황", "트라우마", "충격", "위험했",
    ]

    SELF_HARM_HINTS = [
        "죽고 싶", "자살", "극단적 선택", "내가 없어졌으면", "해치고 싶", "끝내고 싶",
    ]

    CHAT_ADVICE_HINTS = [
        "습관", "루틴", "방법", "팁", "요령", "어떻게", "어떡", "도움", "실천",
        "정리", "집중", "기록", "계획",
    ]

    RECOMMEND_FOLLOWUP_CHAT_HINTS = [
        "왜 추천", "추천한", "추천해준", "방금 추천", "이 책", "그 책",
        "어떤 내용", "줄거리", "핵심", "난이도", "몇 쪽", "페이지",
    ]

    EXPLICIT_NEW_RECOMMEND_HINTS = [
        "추천해줘", "추천해줘요", "추천해 주세요", "추천 부탁",
        "더 추천", "추가 추천", "다른 책 추천", "새로운 책 추천", "다시 추천",
    ]

    RECOMMEND_NEGATION_HINTS = [
        "추천 말고", "추천은 말고", "책 추천 말고", "도서 추천 말고",
        "추천은 됐고", "추천 필요 없어", "추천 안 해도", "추천하지 말고",
    ]

    RECOMMEND_IMPLICIT_PATTERNS = [
        r"(뭐|무엇|어떤).{0,8}(읽|볼).{0,8}(책|도서)",
        r"(어떤).{0,8}(책|도서).{0,12}(읽|볼)",
        r"(뭐|무엇|어떤).{0,8}(읽으면|읽을까|읽는 게).{0,6}(좋을까|좋아|좋나요|\?)",
        r"(책|도서).{0,10}(없을까|있을까|있나요|있어\?)",
        r"(읽을|읽기).{0,6}(만한|좋은).{0,8}(책|도서)",
        r"(읽을|읽기).{0,6}(만한|좋은).{0,8}(소설|에세이|작품)",
        r"(소설|에세이|시집|자기계발서).{0,10}(있을까|있나요|없을까)",
        r"(추천).{0,8}(부탁|가능|해줄래|해 줄래)",
        r"(소개).{0,8}(해줘|해 줄래|해줄래)",
        r"(골라).{0,8}(줘|줄래|주세요)",
    ]

    FOLLOWUP_IMPLICIT_PATTERNS = [
        r"(왜).{0,8}(추천)",
        r"(추천).{0,8}(이유|근거)",
        r"(방금|아까|이전|직전).{0,10}(추천)",
        r"(\d+|첫|두|세|네|다섯).{0,6}(번째|권|책).{0,10}(내용|설명|줄거리|요약)",
        r"(이 책|그 책|해당 책).{0,10}(내용|설명|줄거리|요약|어때)",
    ]

    KOREAN_SUFFIXES = (
        "의", "을", "를", "은", "는", "이", "가", "와", "과", "도", "만", "께", "들",
    )

    CHILDREN_HINTS = {
        "어린이", "아이", "아동", "초등", "동화", "유아", "청소년", "중학생", "고등학생",
    }

    ENTITY_HINTS = {
        "작가", "저자", "시리즈", "작품", "카네기",
    }

    @staticmethod
    def _parse_book_ids(raw: Optional[str]) -> List[int]:
        if not raw:
            return []
        result: List[int] = []
        for token in raw.split(","):
            value = token.strip()
            if not value.isdigit():
                continue
            result.append(int(value))
        return result

    @staticmethod
    def parse_recommended_book_ids(raw: Optional[str]) -> List[int]:
        return RecommendationService._parse_book_ids(raw)

    @staticmethod
    def _recent_bestseller_cutoff_date():
        return (datetime.now() - timedelta(days=RecommendationService.RECENT_BESTSELLER_WINDOW_DAYS)).date()

    @staticmethod
    def _order_recent_popular(query):
        return query.order_by(
            Book.is_popular.desc(),
            Book.click_count.desc(),
            Book.review_count.desc(),
            Book.rating.desc(),
            Book.published_date.desc(),
            Book.id.desc(),
        )

    @staticmethod
    def _apply_recent_popular_filter(query):
        cutoff = RecommendationService._recent_bestseller_cutoff_date()
        return query.filter(
            Book.published_date >= cutoff,
            or_(Book.is_popular.is_(True), Book.click_count > 0),
        )

    @staticmethod
    def classify_user_intent(message: str) -> str:
        text = re.sub(r"\s+", " ", (message or "").strip().lower())
        if not text:
            return "chat"

        has_recommend_negation = any(
            hint in text for hint in RecommendationService.RECOMMEND_NEGATION_HINTS
        )
        if has_recommend_negation:
            return "chat"

        has_direct_recommend = any(
            phrase in text for phrase in RecommendationService.RECOMMEND_DIRECT_PHRASES
        )
        has_explicit_new_recommend = any(
            hint in text for hint in RecommendationService.EXPLICIT_NEW_RECOMMEND_HINTS
        )
        has_recommend_action = any(
            hint in text for hint in RecommendationService.RECOMMEND_ACTION_HINTS
        )
        has_book_context = any(
            hint in text for hint in RecommendationService.BOOK_CONTEXT_HINTS
        )
        has_theme_context = any(
            keyword in text for keyword in RecommendationService.KEYWORD_MAPPING.keys()
        )
        has_chat_priority = any(
            hint in text for hint in RecommendationService.CHAT_PRIORITY_HINTS
        )
        has_advice_hint = any(
            hint in text for hint in RecommendationService.CHAT_ADVICE_HINTS
        )
        has_smalltalk = any(
            hint in text for hint in RecommendationService.SMALLTALK_HINTS
        )
        has_crisis_context = any(
            hint in text for hint in RecommendationService.CRISIS_CHAT_HINTS
        )
        has_self_harm_context = any(
            hint in text for hint in RecommendationService.SELF_HARM_HINTS
        )
        has_followup_chat = any(
            hint in text for hint in RecommendationService.RECOMMEND_FOLLOWUP_CHAT_HINTS
        )
        has_followup_pattern = any(
            re.search(pattern, text) for pattern in RecommendationService.FOLLOWUP_IMPLICIT_PATTERNS
        )
        has_implicit_recommend = any(
            re.search(pattern, text) for pattern in RecommendationService.RECOMMEND_IMPLICIT_PATTERNS
        )
        has_book_index = RecommendationService.extract_followup_book_index(text) is not None
        asks_reason = RecommendationService.is_reason_question(text)
        asks_detail = RecommendationService.is_detail_question(text)

        # 자해/극단적 선택 뉘앙스는 항상 대화 응대 우선
        if has_self_harm_context:
            return "chat"

        # 사고/충격 맥락은 명시적 추천 요청이 아니면 대화 응대 우선
        if (
            has_crisis_context
            and not has_direct_recommend
            and not has_explicit_new_recommend
            and not has_recommend_action
        ):
            return "chat"

        # "책 읽기 습관/방법" 같은 문장은 추천 요청이 아니면 chat으로 강제 분기
        if (
            has_advice_hint
            and not has_direct_recommend
            and not has_explicit_new_recommend
            and not has_recommend_action
            and not has_implicit_recommend
        ):
            return "chat"

        recommend_score = 0
        followup_score = 0
        chat_score = 0

        if has_direct_recommend:
            recommend_score += 10
        if has_explicit_new_recommend:
            recommend_score += 9
        if has_implicit_recommend:
            recommend_score += 7
        if has_recommend_action:
            recommend_score += 4
        if has_book_context:
            recommend_score += 3
        if has_theme_context:
            recommend_score += 2

        if has_followup_chat:
            followup_score += 7
        if has_followup_pattern:
            followup_score += 7
        if has_book_index:
            followup_score += 5
        if asks_reason:
            followup_score += 4
        if asks_detail:
            followup_score += 4

        if has_chat_priority:
            chat_score += 3
        if has_smalltalk:
            chat_score += 4
        if has_advice_hint:
            chat_score += 4

        # 새 추천을 명시하면 followup보다 recommend를 우선.
        if has_explicit_new_recommend:
            recommend_score += 4
            followup_score -= 3

        # 대화/감정 표현만 있는 경우 chat 우선.
        if has_smalltalk and not (has_recommend_action or has_direct_recommend or has_implicit_recommend):
            chat_score += 4

        if recommend_score >= max(followup_score, chat_score) and recommend_score >= 6:
            return "recommend"
        if followup_score >= max(recommend_score, chat_score) and followup_score >= 6:
            return "followup"
        return "chat"

    @staticmethod
    def is_recommendation_followup(message: str) -> bool:
        return RecommendationService.classify_user_intent(message) == "followup"

    @staticmethod
    def is_recommendation_request(message: str) -> bool:
        return RecommendationService.classify_user_intent(message) == "recommend"

    @staticmethod
    def has_explicit_new_recommendation_request(message: str) -> bool:
        text = (message or "").lower()
        return any(token in text for token in RecommendationService.EXPLICIT_NEW_RECOMMEND_HINTS)

    @staticmethod
    def has_followup_reference(message: str) -> bool:
        text = (message or "").lower()
        return any(token in text for token in RecommendationService.RECOMMEND_FOLLOWUP_CHAT_HINTS)

    @staticmethod
    def is_reason_question(message: str) -> bool:
        text = (message or "").lower()
        return any(token in text for token in ["왜 추천", "추천 이유", "왜 이 책", "이유가", "왜 골랐"])

    @staticmethod
    def is_detail_question(message: str) -> bool:
        text = (message or "").lower()
        return any(token in text for token in ["어떤 내용", "무슨 내용", "줄거리", "핵심", "요약", "설명"])

    @staticmethod
    def extract_followup_book_index(message: str) -> Optional[int]:
        text = (message or "").lower()
        numeric_match = re.search(r"(\d+)\s*(번째|번|권|책)", text)
        if numeric_match:
            try:
                number = int(numeric_match.group(1))
                if number >= 1:
                    return number - 1
            except Exception:
                pass

        keyword_map = {
            0: ["첫번째", "첫 번째", "첫째", "첫 권", "첫 책", "1번"],
            1: ["두번째", "두 번째", "둘째", "두 권", "두 책", "2번"],
            2: ["세번째", "세 번째", "셋째", "세 권", "세 책", "3번"],
            3: ["네번째", "네 번째", "넷째", "네 권", "네 책", "4번"],
            4: ["다섯번째", "다섯 번째", "다섯째", "다섯 권", "다섯 책", "5번"],
        }
        for index, tokens in keyword_map.items():
            if any(token in text for token in tokens):
                return index
        return None

    @staticmethod
    def get_latest_recommendation_history(
        db: Session,
        user: User,
    ) -> Optional[RecommendationHistory]:
        return (
            db.query(RecommendationHistory)
            .filter(
                RecommendationHistory.user_id == user.id,
                RecommendationHistory.recommended_book_ids.isnot(None),
                RecommendationHistory.recommended_book_ids != "",
            )
            .order_by(RecommendationHistory.created_at.desc(), RecommendationHistory.id.desc())
            .first()
        )

    @staticmethod
    def trim_text(text: Optional[str], limit: int = 180) -> str:
        compact = re.sub(r"\s+", " ", (text or "").strip())
        if len(compact) <= limit:
            return compact
        return compact[:limit].rstrip() + "..."

    @staticmethod
    def get_recent_recommended_book_ids(
        db: Session,
        user: User,
        history_limit: int = 20,
        max_ids: int = 120,
    ) -> List[int]:
        histories = (
            db.query(RecommendationHistory)
            .filter(RecommendationHistory.user_id == user.id)
            .order_by(RecommendationHistory.created_at.desc(), RecommendationHistory.id.desc())
            .limit(max(1, history_limit))
            .all()
        )

        deduped: List[int] = []
        seen = set()
        for history in histories:
            for book_id in RecommendationService._parse_book_ids(history.recommended_book_ids):
                if book_id in seen:
                    continue
                seen.add(book_id)
                deduped.append(book_id)
                if len(deduped) >= max_ids:
                    return deduped
        return deduped

    @staticmethod
    def _diversify_books(books: List[Book], limit: int) -> List[Book]:
        if limit <= 0 or not books:
            return []
        if len(books) <= limit:
            return books

        # 랜덤 셔플은 질문 의도와 무관한 책을 섞을 수 있어 카테고리 균형만 제한적으로 적용
        selected: List[Book] = []
        category_counter: dict[str, int] = {}

        for book in books:
            if len(selected) >= limit:
                break
            category = (book.category or "").strip().lower()
            category_count = category_counter.get(category, 0)
            if category and category_count >= 2 and len(selected) < (limit - 1):
                continue
            selected.append(book)
            if category:
                category_counter[category] = category_count + 1

        if len(selected) < limit:
            selected_ids = {book.id for book in selected}
            for book in books:
                if len(selected) >= limit:
                    break
                if book.id in selected_ids:
                    continue
                selected.append(book)
                selected_ids.add(book.id)

        return selected[:limit]

    @staticmethod
    def _extract_query_terms(message: str) -> List[str]:
        compact = message.lower().replace("\n", " ")
        raw_tokens = re.findall(r"[가-힣a-zA-Z0-9]+", compact)
        terms: List[str] = []
        for token in raw_tokens:
            token = token.strip()
            if len(token) < 2:
                continue
            if token in RecommendationService.STOPWORDS:
                continue
            terms.append(token)
            for suffix in RecommendationService.KOREAN_SUFFIXES:
                if token.endswith(suffix) and len(token) - len(suffix) >= 2:
                    terms.append(token[:-len(suffix)])
                    break
        deduped: List[str] = []
        for term in terms:
            if term in deduped:
                continue
            deduped.append(term)
        return deduped[:15]

    @staticmethod
    def _extract_active_intents(message: str) -> List[str]:
        message_lower = message.lower()
        intents: List[str] = []
        for intent, synonyms in RecommendationService.INTENT_SYNONYMS.items():
            if any(keyword in message_lower for keyword in synonyms):
                intents.append(intent)
        return intents

    @staticmethod
    def _is_children_request(message: str, terms: List[str]) -> bool:
        text = (message or "").lower()
        if any(hint in text for hint in RecommendationService.CHILDREN_HINTS):
            return True
        return any(term in RecommendationService.CHILDREN_HINTS for term in terms)

    @staticmethod
    def _match_count(content: str, terms: List[str]) -> int:
        if not content or not terms:
            return 0
        lowered = content.lower()
        return sum(1 for term in terms if term and term in lowered)

    @staticmethod
    def _is_strict_entity_request(message: str, terms: List[str], entity_books: List[Book]) -> bool:
        if not terms or not entity_books:
            return False

        message_lower = (message or "").lower()
        if any(hint in message_lower for hint in RecommendationService.ENTITY_HINTS):
            return True

        # 일반 감정/상황 단어를 제외한 고유 토큰이 author/title에 강하게 맞으면 strict 모드로 처리
        generic_terms = {
            synonym
            for synonyms in RecommendationService.INTENT_SYNONYMS.values()
            for synonym in synonyms
        }
        specific_terms = [term for term in terms if term not in generic_terms]
        if not specific_terms:
            return False

        top_books = entity_books[: min(8, len(entity_books))]
        for book in top_books:
            author_title = f"{book.author or ''} {book.title or ''}".lower()
            if RecommendationService._match_count(author_title, specific_terms) >= 1:
                return True
        return False

    @staticmethod
    def _book_text_blob(book: Book) -> str:
        return " ".join([
            (book.title or ""),
            (book.description or ""),
            (book.keywords or ""),
            (book.category or ""),
            (book.author or ""),
        ]).lower()

    @staticmethod
    def _rank_books_by_message(
        books: List[Book],
        message: str,
        theme: str,
        target_themes: Optional[List[str]] = None,
        strict_mode: bool = False,
    ) -> List[Book]:
        if not books:
            return []

        terms = RecommendationService._extract_query_terms(message)
        intents = RecommendationService._extract_active_intents(message)
        children_request = RecommendationService._is_children_request(message, terms)
        hinted_categories = set()
        for intent in intents:
            hinted_categories.update(RecommendationService.CATEGORY_HINTS.get(intent, set()))

        def score(book: Book) -> float:
            blob = RecommendationService._book_text_blob(book)
            title = (book.title or "").lower()
            author = (book.author or "").lower()
            category = (book.category or "").lower()
            keywords = (book.keywords or "").lower()
            description = (book.description or "").lower()
            s = 0.0

            # 기본 품질 점수
            s += float(book.rating or 0) * 1.2
            s += min(float(book.review_count or 0), 5000.0) / 1000.0
            if (book.theme or "") == theme:
                s += 1.2
            if target_themes and (book.theme or "") in target_themes:
                s += 1.0

            # 사용자 문장과 직접 매칭
            for term in terms:
                if term in author:
                    s += 18.0 if strict_mode else 12.0
                if term in title:
                    s += 14.0 if strict_mode else 8.0
                if term in keywords:
                    s += 6.0
                if term in category:
                    s += 4.0
                if term in description:
                    s += 3.0
                if term in blob:
                    s += 1.0

            # 감정/상황 의도 기반 보정
            for intent in intents:
                for synonym in RecommendationService.INTENT_SYNONYMS.get(intent, []):
                    if synonym in title:
                        s += 7.0
                    if synonym in keywords:
                        s += 5.0
                    if synonym in description:
                        s += 3.0
                if category in RecommendationService.CATEGORY_HINTS.get(intent, set()):
                    s += 2.0
                if intent == "이슈" and (book.theme or "") in {"work", "growth", "goals"}:
                    s += 2.5

            if hinted_categories and category and category not in hinted_categories:
                s -= 4.0

            if category == "children" and not children_request:
                s -= 12.0

            if "이슈" in intents and (book.theme or "") == "healing":
                s -= 8.0
            if "사랑" in intents and category in {"economics", "self-improvement"}:
                s -= 7.0
            if "관계" in intents and category in {"economics", "business", "technology"}:
                s -= 6.0
            if "관계" in intents and (book.theme or "") == "healing":
                s += 2.0
            if "가족" in intents and category in {"economics", "business", "technology"}:
                s -= 8.0
            if "가족" in intents and (book.theme or "") == "healing":
                s += 2.5
            if "업무" in intents and category in {"children", "novel"}:
                s -= 7.0

            if strict_mode and not any(term in blob for term in terms):
                s -= 16.0

            return s

        return sorted(books, key=score, reverse=True)

    @staticmethod
    def _infer_theme_from_books(books: List[Book]) -> Optional[str]:
        if not books:
            return None
        counter: dict[str, int] = {}
        for book in books:
            key = (book.theme or "").strip()
            if not key:
                continue
            counter[key] = counter.get(key, 0) + 1
        if not counter:
            return None
        return sorted(counter.items(), key=lambda item: item[1], reverse=True)[0][0]
    
    @staticmethod
    def extract_theme_from_message(message: str) -> Tuple[str, str]:
        """
        메시지에서 테마 추출
        """
        message_lower = message.lower()
        token_list = re.findall(r"[가-힣a-zA-Z0-9]+", message_lower)
        token_set = set(token_list)
        active_intents = RecommendationService._extract_active_intents(message)
        if active_intents:
            for intent in ["이슈", "업무", "목표", "성장", "관계", "가족", "위로", "사랑"]:
                if intent in active_intents:
                    mapped_themes = RecommendationService.INTENT_THEME_PRIORITY.get(intent, [])
                    if mapped_themes:
                        return mapped_themes[0], f"{intent} 관련"

        for keyword, theme in RecommendationService.KEYWORD_MAPPING.items():
            if keyword in token_set:
                return theme, f"{keyword} 관련"

        return "growth", "일상과 성장"
    
    @staticmethod
    def get_recommendations(
        db: Session,
        message: str,
        limit: int = 5,
        exclude_book_ids: Optional[List[int]] = None,
    ) -> Tuple[str, List[Book], str]:
        """
        키워드 기반 도서 추천
        
        Returns:
            (AI 응답 메시지, 추천 도서 목록, 테마) 튜플
        """
        theme, _reason_template = RecommendationService.extract_theme_from_message(message)
        
        excluded_ids = {book_id for book_id in (exclude_book_ids or []) if isinstance(book_id, int)}
        pool_size = max(limit * 8, 30)
        query_terms = RecommendationService._extract_query_terms(message)
        active_intents = RecommendationService._extract_active_intents(message)
        recent_cutoff_date = RecommendationService._recent_bestseller_cutoff_date()

        # 저자/제목 고유명사 매칭을 최우선으로 가져온다.
        strong_entity_books: List[Book] = []
        if query_terms:
            entity_filters = []
            for term in query_terms[:8]:
                like = f"%{term}%"
                entity_filters.extend([
                    Book.author.ilike(like),
                    Book.title.ilike(like),
                    Book.keywords.ilike(like),
                ])
            strong_query = RecommendationService._apply_recent_popular_filter(
                db.query(Book).filter(or_(*entity_filters))
            )
            if excluded_ids:
                strong_query = strong_query.filter(~Book.id.in_(excluded_ids))
            strong_entity_books = (
                strong_query
                .order_by(Book.rating.desc(), Book.review_count.desc(), Book.id.desc())
                .limit(max(limit * 4, 28))
                .all()
            )

        target_themes = [theme]
        for intent in active_intents:
            for mapped_theme in RecommendationService.INTENT_THEME_PRIORITY.get(intent, []):
                if mapped_theme not in target_themes:
                    target_themes.append(mapped_theme)
        inferred_theme = RecommendationService._infer_theme_from_books(strong_entity_books)
        if inferred_theme and inferred_theme not in target_themes:
            target_themes = [inferred_theme] + target_themes
            theme = inferred_theme

        strict_entity_mode = RecommendationService._is_strict_entity_request(
            message=message,
            terms=query_terms,
            entity_books=strong_entity_books,
        )

        if strict_entity_mode and strong_entity_books:
            strict_ranked = RecommendationService._rank_books_by_message(
                books=strong_entity_books,
                message=message,
                theme=theme,
                target_themes=target_themes,
                strict_mode=True,
            )
            if len(strict_ranked) >= limit:
                return (
                    "질문에 직접 맞닿는 저자/제목 중심으로 우선 추천해드립니다.",
                    strict_ranked[:limit],
                    theme,
                )

        themed_query = RecommendationService._apply_recent_popular_filter(
            db.query(Book).filter(Book.theme.in_(target_themes))
        )
        if excluded_ids:
            themed_query = themed_query.filter(~Book.id.in_(excluded_ids))

        priority_terms: List[str] = []
        for term in query_terms[:8]:
            if term not in priority_terms:
                priority_terms.append(term)
        for intent in active_intents[:2]:
            for synonym in RecommendationService.INTENT_SYNONYMS.get(intent, [])[:4]:
                if synonym not in priority_terms:
                    priority_terms.append(synonym)

        matched_books: List[Book] = []
        if priority_terms:
            filters = []
            for term in priority_terms[:12]:
                like = f"%{term}%"
                filters.extend([
                    Book.title.ilike(like),
                    Book.description.ilike(like),
                    Book.keywords.ilike(like),
                    Book.category.ilike(like),
                    Book.author.ilike(like),
                ])
            matched_query = RecommendationService._apply_recent_popular_filter(db.query(Book))
            if excluded_ids:
                matched_query = matched_query.filter(~Book.id.in_(excluded_ids))
            matched_books = (
                RecommendationService._order_recent_popular(
                    matched_query.filter(or_(*filters))
                )
                .limit(max(limit * 3, 24))
                .all()
            )

        recent_priority_query = RecommendationService._apply_recent_popular_filter(db.query(Book))
        if target_themes:
            recent_priority_query = recent_priority_query.filter(Book.theme.in_(target_themes))
        if excluded_ids:
            recent_priority_query = recent_priority_query.filter(~Book.id.in_(excluded_ids))
        recent_priority_books = (
            RecommendationService._order_recent_popular(recent_priority_query)
            .limit(max(limit * 4, 24))
            .all()
        )

        broader_recent_query = RecommendationService._apply_recent_popular_filter(db.query(Book))
        if excluded_ids:
            broader_recent_query = broader_recent_query.filter(~Book.id.in_(excluded_ids))
        broader_recent_books = (
            RecommendationService._order_recent_popular(broader_recent_query)
            .limit(max(limit * 4, 24))
            .all()
        )

        base_pool = (
            RecommendationService._order_recent_popular(themed_query)
            .limit(pool_size)
            .all()
        )

        # 최근 3개월 인기/베스트셀러를 우선 배치하고, 나머지는 테마 풀로 채운다.
        book_pool: List[Book] = []
        seen_ids = set()
        for book in strong_entity_books + recent_priority_books + matched_books + broader_recent_books + base_pool:
            if book.id in seen_ids:
                continue
            seen_ids.add(book.id)
            book_pool.append(book)
            if len(book_pool) >= pool_size:
                break

        # 제외 집합으로 인해 후보가 부족하면 같은 테마에서 보충
        if len(book_pool) < limit:
            current_ids = {book.id for book in book_pool}
            fallback_query = RecommendationService._apply_recent_popular_filter(
                db.query(Book).filter(Book.theme.in_(target_themes))
            )
            if current_ids:
                fallback_query = fallback_query.filter(~Book.id.in_(current_ids))
            fallback_books = (
                RecommendationService._order_recent_popular(fallback_query)
                .limit(limit - len(book_pool))
                .all()
            )
            book_pool.extend(fallback_books)

        ranked_books = RecommendationService._rank_books_by_message(
            books=book_pool,
            message=message,
            theme=theme,
            target_themes=target_themes,
            strict_mode=strict_entity_mode,
        )
        books = ranked_books[:limit] if strict_entity_mode else RecommendationService._diversify_books(ranked_books, limit)
        
        theme_messages = {
            "work": "업무와 자기계발에 도움이 되는 도서를 추천해드립니다.",
            "healing": "마음의 휴식과 위로를 줄 수 있는 도서를 추천해드립니다.",
            "growth": "지적 성장과 배움에 도움이 되는 도서를 추천해드립니다.",
            "goals": "목표 달성과 습관 형성에 도움이 되는 도서를 추천해드립니다.",
        }
        
        ai_message = theme_messages.get(theme, "다음 도서를 추천해드립니다.")
        
        return ai_message, books, theme
    
    @staticmethod
    def save_history(
        db: Session,
        user: User,
        user_message: str,
        ai_response: str,
        book_ids: List[int],
        theme: str
    ) -> RecommendationHistory:
        """
        추천 히스토리 저장
        """
        history = RecommendationHistory(
            user_id=user.id,
            user_message=user_message,
            ai_response=ai_response,
            recommended_book_ids=",".join(map(str, book_ids)),
            theme=theme
        )
        
        db.add(history)
        db.commit()
        db.refresh(history)
        
        return history
    
    @staticmethod
    def get_user_histories(
        db: Session,
        user: User,
        limit: int = 20,
        offset: int = 0
    ) -> Tuple[List[RecommendationHistory], int]:
        """
        사용자 추천 히스토리 조회
        """
        total = db.query(RecommendationHistory)\
            .filter(RecommendationHistory.user_id == user.id)\
            .count()
        
        histories = db.query(RecommendationHistory)\
            .filter(RecommendationHistory.user_id == user.id)\
            .order_by(RecommendationHistory.created_at.desc())\
            .limit(limit)\
            .offset(offset)\
            .all()
        
        return histories, total
    
    @staticmethod
    def get_history_by_id(
        db: Session,
        user: User,
        history_id: int
    ) -> RecommendationHistory:
        """
        특정 히스토리 조회
        """
        return db.query(RecommendationHistory)\
            .filter(
                RecommendationHistory.id == history_id,
                RecommendationHistory.user_id == user.id
            )\
            .first()

    @staticmethod
    def save_failure_case(
        db: Session,
        user: User,
        user_message: str,
        ai_response: str,
        failure_reason: str,
        stage: str = "recommend",
        book_ids: Optional[List[int]] = None,
        theme: Optional[str] = None,
        source_history_id: Optional[int] = None,
        provider_attempts: Optional[str] = None,
        ai_provider: Optional[str] = None,
        ai_model: Optional[str] = None,
    ) -> RecommendationFailureCase:
        """
        실패/폴백 케이스 스냅샷 저장
        """
        safe_stage = stage if stage in {"chat_only", "recommend"} else "recommend"
        safe_reason = (failure_reason or "unknown").strip() or "unknown"
        safe_book_ids = ",".join(map(str, (book_ids or [])))

        failure_case = RecommendationFailureCase(
            user_id=user.id,
            source_history_id=source_history_id,
            source_history_deleted=False,
            stage=safe_stage,
            failure_reason=safe_reason,
            provider_attempts=provider_attempts,
            ai_provider=ai_provider,
            ai_model=ai_model,
            user_message=user_message,
            ai_response=ai_response,
            recommended_book_ids=safe_book_ids,
            theme=theme,
        )

        db.add(failure_case)
        db.commit()
        db.refresh(failure_case)
        return failure_case

    @staticmethod
    def delete_history_by_id(
        db: Session,
        user: User,
        history_id: int
    ) -> bool:
        """
        특정 추천 히스토리 삭제
        """
        history = db.query(RecommendationHistory)\
            .filter(
                RecommendationHistory.id == history_id,
                RecommendationHistory.user_id == user.id
            )\
            .first()

        if not history:
            return False

        db.query(RecommendationFailureCase)\
            .filter(
                RecommendationFailureCase.user_id == user.id,
                RecommendationFailureCase.source_history_id == history.id
            )\
            .update(
                {
                    "source_history_deleted": True,
                    "source_deleted_at": func.now(),
                },
                synchronize_session=False
            )

        db.delete(history)
        db.commit()
        return True
