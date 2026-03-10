from __future__ import annotations

import re
import signal
import threading
from datetime import datetime
from typing import List

from sqlalchemy.orm import Session

from app.models.book import Book
from app.services.ai_feature_service import AIFeatureService


class BookAIEnrichmentService:
    AI_NOTICE = ""
    MIN_DESCRIPTION_LENGTH = 80
    AI_TIMEOUT_SECONDS = 20
    TOPIC_LABELS = {
        "work": "일과 커리어",
        "healing": "힐링",
        "growth": "성장",
        "goals": "목표 달성",
        "humanities": "인문",
        "science": "과학",
        "economics": "경제·경영",
        "novel": "소설",
        "essay": "에세이",
        "art": "예술",
        "children": "어린이",
        "comic": "만화",
        "history": "역사",
        "philosophy": "철학",
        "technology": "기술",
        "self-improvement": "자기계발",
    }
    OVERVIEW_KEYS = ("핵심 주제", "책 분위기", "추천 독자", "읽기 포인트")

    @classmethod
    def _build_prompt(cls, book: Book) -> str:
        return (
            "다음 도서 메타데이터를 바탕으로 독자에게 보여줄 상세 소개 문구를 한국어로 정리해줘.\n"
            "과장하거나 광고처럼 쓰지 말고, 책의 성격을 차분하고 자연스럽게 설명해.\n"
            "제공된 정보 안에서만 말하고, 실제 내용이나 저자의 의도를 단정적으로 꾸며내지 마.\n"
            "동일한 표현을 반복하지 말고, 문장마다 다른 정보를 담아줘.\n"
            "'AI', '메타데이터', '참고용', '정보 없음' 같은 표현은 절대 쓰지 마.\n"
            "출력 형식은 정확히 아래 형식을 따라.\n\n"
            "[책소개]\n"
            "4~5문장 분량의 자연스러운 소개문\n\n"
            "[한눈에보기]\n"
            "핵심 주제: 한 줄\n"
            "책 분위기: 한 줄\n"
            "추천 독자: 한 줄\n"
            "읽기 포인트: 한 줄\n\n"
            "[추천포인트]\n"
            "4~5문장 분량의 자연스러운 추천 코멘트\n\n"
            f"제목: {book.title}\n"
            f"저자: {book.author}\n"
            f"출판사: {book.publisher or '정보 없음'}\n"
            f"출간일: {book.published_date or '정보 없음'}\n"
            f"테마: {book.theme or '정보 없음'}\n"
            f"카테고리: {book.category or '정보 없음'}\n"
            f"책 소개: {book.description or '정보 없음'}"
        )

    @classmethod
    def _fallback_description(cls, book: Book) -> str:
        return "\n".join(cls._fallback_description_lines(book))

    @classmethod
    def _fallback_description_lines(cls, book: Book) -> List[str]:
        topic = cls._topic_label(book.theme or book.category)
        return [
            f"「{book.title or '이 책'}」은 {topic}와 맞닿아 있는 질문을 차분하게 들여다보게 만드는 책입니다.",
            f"{book.author or '저자 미상'}의 시선을 따라가다 보면 주제를 빠르게 결론내리기보다 천천히 곱씹게 되는 흐름을 기대해볼 수 있습니다.",
            f"{topic}에 관심이 있지만 너무 가볍지도 지나치게 무겁지도 않은 균형감을 찾는 독자에게 특히 잘 맞을 가능성이 있습니다.",
            "한 번에 답을 주기보다 여러 장면과 생각거리를 차례로 건네는 책에 가까워, 읽는 동안 자신의 감각으로 의미를 정리해볼 수 있습니다.",
            "선명한 주장만 확인하기보다 책이 만들어내는 분위기와 문제의식을 함께 따라가고 싶은 독자라면 더 또렷하게 읽힐 수 있습니다.",
        ]

    @classmethod
    def _fallback_recommendation_lines(cls, book: Book) -> List[str]:
        topic = cls._topic_label(book.theme or book.category)
        return [
            f"「{book.title or '이 책'}」은 {topic}와 맞닿아 있는 문제의식을 중심으로 흐름을 따라가 볼 수 있는 책으로 보입니다.",
            f"{book.author or '저자 미상'}의 시선으로 주제를 차분하게 풀어가며, 지나치게 자극적이기보다 생각을 오래 붙들게 만드는 결을 기대해볼 수 있습니다.",
            f"{topic}에 관심이 있거나 비슷한 문제를 자신의 속도로 정리해보고 싶은 독자에게 특히 잘 맞을 가능성이 있습니다.",
            "읽기 전에는 이 책이 어떤 질문을 붙들고 있는지, 그리고 그 질문을 어떤 톤으로 풀어가는지 먼저 살펴보면 좋습니다.",
            "가볍게 훑기보다 한 문장씩 곱씹으며 책의 분위기와 문제의식을 함께 따라가려는 독자에게 더 또렷하게 남을 수 있습니다.",
        ]

    @classmethod
    def _fallback_overview(cls, book: Book) -> dict[str, str]:
        topic = cls._topic_label(book.theme or book.category)
        category = cls._topic_label(book.category)
        mood_map = {
            "healing": "감정을 가라앉히며 천천히 읽기 좋은 잔잔한 결이 중심입니다.",
            "growth": "현재의 고민을 정리하며 한 단계 더 나아가고 싶을 때 잘 맞는 밀도의 책입니다.",
            "work": "일과 커리어를 현실적으로 돌아보게 만드는 단단한 흐름이 살아 있습니다.",
            "goals": "실행 의지를 다잡고 방향을 점검하고 싶을 때 읽기 좋은 집중감이 있습니다.",
            "novel": "서사와 장면의 흐름을 따라가며 감정의 결을 오래 남기는 분위기가 강합니다.",
            "essay": "개인의 시선과 문장 호흡을 따라가며 천천히 읽기 좋은 분위기입니다.",
        }
        mood = mood_map.get(str(book.theme or "").strip().lower(), f"{topic}를 차분하게 따라가며 읽을 수 있는 흐름이 중심입니다.")
        return {
            "핵심 주제": f"{topic}와 {category} 흐름 안에서 이 책이 붙드는 문제의식을 빠르게 파악할 수 있습니다.",
            "책 분위기": mood,
            "추천 독자": f"{topic}에 관심이 있거나 {category} 계열 책을 자신의 속도로 곱씹어 읽고 싶은 독자에게 잘 맞습니다.",
            "읽기 포인트": "줄거리나 결론보다 책이 어떤 질문을 붙들고 어떤 리듬으로 이야기를 풀어가는지에 집중해서 보면 좋습니다.",
        }

    @classmethod
    def _topic_label(cls, raw_value: str | None) -> str:
        value = str(raw_value or "").strip().lower()
        if not value:
            return "주요 주제"
        return cls.TOPIC_LABELS.get(value, raw_value or "주요 주제")

    @classmethod
    def _parse_summary(cls, raw_text: str, book: Book) -> str:
        text = str(raw_text or "").strip()
        if not text:
            return cls._build_structured_fallback(book)
        if "[책소개]" not in text or "[한눈에보기]" not in text or "[추천포인트]" not in text:
            return cls._build_structured_fallback(book, recommendation_seed=text)
        return text

    @classmethod
    def _extract_section(cls, text: str, name: str, next_names: list[str]) -> str:
        markers = "|".join(re.escape(item) for item in next_names)
        match = re.search(
            rf"\[{re.escape(name)}\]\s*(.*?)(?=\n\[(?:{markers})\]|\Z)",
            str(text or ""),
            re.DOTALL,
        )
        return match.group(1).strip() if match else ""

    @classmethod
    def _normalize_paragraph_lines(cls, text: str, fallback_lines: List[str]) -> str:
        raw_text = str(text or "").strip()
        if not raw_text:
            return "\n".join(fallback_lines)
        line_based = [line.strip() for line in raw_text.splitlines() if line.strip()]
        if len(line_based) >= 4:
            candidate_lines = line_based[:5]
        else:
            candidate_lines = [
                sentence.strip()
                for sentence in re.split(r"(?<=[.!?。！？…])\s+", raw_text)
                if sentence.strip()
            ][:5]

        normalized_lines: List[str] = []
        for index in range(min(len(candidate_lines), 5)):
            cleaned = re.sub(r"^[\-\d\.\)\s]+", "", candidate_lines[index]).strip()
            fallback = fallback_lines[index] if index < len(fallback_lines) else cleaned
            if cls._looks_unreliable_recommendation_line(cleaned):
                normalized_lines.append(fallback)
            else:
                normalized_lines.append(cleaned)

        while len(normalized_lines) < 4 and len(normalized_lines) < len(fallback_lines):
            normalized_lines.append(fallback_lines[len(normalized_lines)])

        return "\n".join(normalized_lines[:5])

    @classmethod
    def _normalize_description_lines(cls, text: str, book: Book | None = None) -> str:
        if book is None:
            return str(text or "").strip()
        return cls._normalize_paragraph_lines(text, cls._fallback_recommendation_lines(book))

    @classmethod
    def _normalize_book_intro(cls, text: str, book: Book) -> str:
        return cls._normalize_paragraph_lines(text, cls._fallback_description_lines(book))

    @classmethod
    def _parse_overview_section(cls, text: str, book: Book) -> dict[str, str]:
        fallback = cls._fallback_overview(book)
        parsed: dict[str, str] = {}
        for key in cls.OVERVIEW_KEYS:
            match = re.search(rf"{re.escape(key)}\s*:\s*(.+)", text)
            value = match.group(1).strip() if match else ""
            parsed[key] = fallback[key] if cls._looks_unreliable_overview_value(value) else value
        return parsed

    @staticmethod
    def _looks_unreliable_overview_value(text: str) -> bool:
        value = str(text or "").strip()
        if not value:
            return True
        if len(value) < 12 or len(value) > 90:
            return True
        forbidden_phrases = ("AI", "메타데이터", "참고용", "정보 없음", "실제", "추정")
        if any(phrase in value for phrase in forbidden_phrases):
            return True
        if not re.search(r"[가-힣]", value):
            return True
        return False

    @classmethod
    def _build_structured_fallback(cls, book: Book, recommendation_seed: str | None = None) -> str:
        overview = cls._fallback_overview(book)
        recommendation = cls._normalize_description_lines(recommendation_seed or "", book)
        description = cls._normalize_book_intro("", book)
        return (
            "[책소개]\n"
            f"{description}\n\n"
            "[한눈에보기]\n"
            f"핵심 주제: {overview['핵심 주제']}\n"
            f"책 분위기: {overview['책 분위기']}\n"
            f"추천 독자: {overview['추천 독자']}\n"
            f"읽기 포인트: {overview['읽기 포인트']}\n\n"
            "[추천포인트]\n"
            f"{recommendation}"
        )

    @classmethod
    def build_insight_payload(cls, book: Book) -> dict[str, object]:
        structured_text = cls._parse_summary(book.ai_description_summary or "", book)
        description_section = cls._extract_section(structured_text, "책소개", ["한눈에보기", "추천포인트"])
        overview_section = cls._extract_section(structured_text, "한눈에보기", ["추천포인트"])
        recommendation_section = cls._extract_section(structured_text, "추천포인트", [])
        return {
            "description_summary": cls._normalize_book_intro(description_section, book),
            "overview": cls._parse_overview_section(overview_section, book),
            "recommendation_comment": cls._normalize_description_lines(recommendation_section, book),
        }

    @staticmethod
    def _looks_unreliable_recommendation_line(text: str) -> bool:
        value = str(text or "").strip()
        if not value:
            return True
        if len(value) < 20 or len(value) > 120:
            return True
        forbidden_phrases = (
            "AI",
            "메타데이터",
            "참고용",
            "정보 없음",
            "저자 약력",
            "목차",
            "실제 책 소개",
        )
        if any(phrase in value for phrase in forbidden_phrases):
            return True
        if value.count("  ") > 0:
            return True
        if not re.search(r"[가-힣]", value):
            return True
        return False

    @classmethod
    def _can_enrich(cls, book: Book) -> bool:
        if not str(book.title or "").strip():
            return False
        if not str(book.author or "").strip():
            return False
        if not str(book.publisher or "").strip():
            return False
        description = str(book.description or "").strip()
        if len(description) < cls.MIN_DESCRIPTION_LENGTH:
            return False
        return True

    @staticmethod
    def _handle_ai_timeout(signum, frame):  # type: ignore[no-untyped-def]
        raise TimeoutError("AI enrichment timed out")

    @classmethod
    def enrich_book(cls, book: Book) -> tuple[str, str | None, str | None]:
        prompt = cls._build_prompt(book)
        use_signal_timeout = threading.current_thread() is threading.main_thread()
        previous_handler = signal.getsignal(signal.SIGALRM) if use_signal_timeout else None
        try:
            if use_signal_timeout:
                signal.signal(signal.SIGALRM, cls._handle_ai_timeout)
                signal.alarm(cls.AI_TIMEOUT_SECONDS)
            result = AIFeatureService.chat_with_user(
                user_message=prompt,
                context_note="도서 메타데이터 기반 추천 포인트 코멘트 생성",
            )
            description_summary = cls._parse_summary(result.get("reply", ""), book)
            return description_summary, result.get("provider"), result.get("model")
        except TimeoutError:
            return (
                cls._fallback_description(book),
                "fallback",
                "timeout",
            )
        except Exception:
            return (
                cls._fallback_description(book),
                "fallback",
                "error",
            )
        finally:
            if use_signal_timeout and previous_handler is not None:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, previous_handler)

    @classmethod
    def enrich_missing_books(cls, db: Session, limit: int = 200) -> dict:
        priority_books = (
            db.query(Book)
            .filter(Book.ai_description_summary.is_(None))
            .order_by(Book.updated_at.desc().nullslast(), Book.id.desc())
            .limit(max(1, limit))
            .all()
        )

        updated = 0
        skipped = 0
        for book in priority_books:
            if not cls._can_enrich(book):
                skipped += 1
                continue
            description_summary, provider, model = cls.enrich_book(book)
            book.ai_description_summary = description_summary
            book.ai_generated_at = datetime.utcnow()
            book.ai_provider = provider
            book.ai_model = model
            updated += 1

        if updated:
            db.commit()

        return {
            "processed": len(priority_books),
            "updated": updated,
            "skipped": skipped,
        }
