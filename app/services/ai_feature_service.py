"""
기능별 AI 라우팅 오케스트레이션 서비스.

- 추천/비교/토론/큐레이터를 app.services.ai 내부 모듈로 호출
- 토론은 각 턴에서 Anthropic Web Search 사용 여부를 모델이 자동 판단
- 외부 모델 실패 시 안전한 폴백 결과 제공
"""

from __future__ import annotations

import json
import random
import re
import time
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests
from sqlalchemy.orm import Session

from app.core.http_client import SSRFProtectionError, validate_outbound_url
from app.models.ai_discussion_session import AIDiscussionSession
from app.models.book import Book

AI_UNIFIED_AVAILABLE = False
AI_UNIFIED_IMPORT_ERROR: Exception | None = None

try:
    from app.services.ai import (
        BookCandidate,
        CompareRequest,
        CuratorCommentRequest,
        DiscussRequest,
        RecommendRequest,
        UnifiedAIService,
    )

    AI_UNIFIED_AVAILABLE = True
except Exception as exc:
    AI_UNIFIED_IMPORT_ERROR = exc
    AI_UNIFIED_AVAILABLE = False
    print(f"❌ 내부 AI 모듈 import 실패: {exc}")


class AIFeatureService:
    """백엔드에서 사용하는 AI 기능 오케스트레이터."""

    CURATORS = [
        {"name": "김서연", "specialty": "문학 전문", "avatar": "김", "themes": ["healing", "growth"]},
        {"name": "이준호", "specialty": "자기계발 전문", "avatar": "이", "themes": ["work", "growth", "goals"]},
        {"name": "박민지", "specialty": "인문 전문", "avatar": "박", "themes": ["work", "growth"]},
        {"name": "최지훈", "specialty": "경영·경제 전문", "avatar": "최", "themes": ["work", "goals"]},
        {"name": "정수아", "specialty": "소설 전문", "avatar": "정", "themes": ["healing"]},
    ]

    _unified_service = None
    _discussion_sessions: Dict[str, dict] = {}
    _discussion_session_ttl_seconds = 60 * 60 * 12  # 12h
    _discussion_web_search_max_uses = 2
    _discussion_repeated_tail_patterns = [
        re.compile(
            r"하지만 이러한 관점이 모든 상황에 적합한 것은 아니며[^\.!?。！？]*[\.!?。！？]\s*"
            r"이 책이 제시하는 통찰은 새로울 수 있지만[^\.!?。！？]*[\.!?。！？]?",
            re.IGNORECASE,
        ),
        re.compile(
            r"다만 이러한 접근법이 모든 상황에 적합한 것은 아니며[^\.!?。！？]*[\.!?。！？]?",
            re.IGNORECASE,
        ),
        re.compile(
            r"상황과 관계에 따라 다양한 접근이 필요할 것 같습니다[\.!?。！？]?",
            re.IGNORECASE,
        ),
        re.compile(
            r"그 내용을 어떻게 해석하고 적용할지는 개인의 가치관과 상황에 따라"
            r"[^\.!?。！？]*[\.!?。！？]?",
            re.IGNORECASE,
        ),
        re.compile(
            r"개인의 가치관과 상황에 따라 달라질 것입니다[\.!?。！？]?",
            re.IGNORECASE,
        ),
        re.compile(
            r"개인의 가치관과 상황에 따라 다르게 활용해야 할 것입니다[\.!?。！？]?",
            re.IGNORECASE,
        ),
    ]
    _discussion_persona_profiles = {
        "empathetic_mate": {
            "name": "따뜻한 독서 메이트",
            "instruction": "공감 한 문장으로 시작하고, 감정 안정에 도움이 되는 현실적 제안을 함께 제시할 것",
            "style": "부드럽고 다정한 말투, 단정 대신 가능성 중심 표현",
        },
        "critical_analyst": {
            "name": "논리 검증가",
            "instruction": "주장-근거-한계를 분리해 설명하고, 반례나 전제 조건을 짧게 제시할 것",
            "style": "차분하고 분석적인 말투, 모호한 표현 최소화",
        },
        "practical_coach": {
            "name": "실전 적용 코치",
            "instruction": "오늘 바로 실행 가능한 행동 1~2개를 포함해 답변할 것",
            "style": "명확하고 실행 중심의 말투",
        },
        "concise_summarizer": {
            "name": "핵심 요약가",
            "instruction": "핵심 결론을 먼저 말하고, 중요한 포인트만 압축해 전달할 것",
            "style": "짧고 밀도 높은 말투",
        },
        "beginner_guide": {
            "name": "입문 가이드",
            "instruction": "어려운 개념을 쉬운 표현과 간단한 예시로 풀어 설명할 것",
            "style": "친절하고 쉬운 설명 중심 말투",
        },
        "balanced_moderator": {
            "name": "균형 토론 파트너",
            "instruction": "질문 의도에 직접 답하고, 균형 잡힌 관점을 간결하게 제시할 것",
            "style": "중립적이고 자연스러운 말투",
        },
    }
    _recommend_persona_profiles = {
        "taste_curator": {
            "name": "취향 저격 큐레이터",
            "instruction": "사용자의 독서 성향과 요청 맥락을 최우선으로 매칭해 추천할 것",
        },
        "beginner_guide": {
            "name": "입문 친화 가이드",
            "instruction": "난이도/가독성을 낮춘 입문 도서를 우선 추천하고 이유를 쉽게 설명할 것",
        },
        "deep_curator": {
            "name": "깊이 탐구 큐레이터",
            "instruction": "주제 밀도, 사유 깊이, 해석 여지를 중심으로 추천할 것",
        },
        "practical_coach": {
            "name": "실전 적용 코치",
            "instruction": "읽고 바로 실천 가능한 도서를 우선 추천할 것",
        },
        "emotion_mate": {
            "name": "감정 케어 메이트",
            "instruction": "정서 회복, 위로, 감정 정리에 도움이 되는 도서를 우선 추천할 것",
        },
        "balanced_advisor": {
            "name": "균형형 북 어드바이저",
            "instruction": "완성도/가독성/주제 적합도를 균형 있게 반영해 추천할 것",
        },
    }

    @classmethod
    def _get_service(cls):
        if not AI_UNIFIED_AVAILABLE:
            return None
        if cls._unified_service is None:
            cls._unified_service = UnifiedAIService()
        return cls._unified_service

    @classmethod
    def get_routing_config(cls) -> Dict[str, Dict[str, str]]:
        service = cls._get_service()
        if service is None:
            return {}
        return service.get_routing_config()

    @staticmethod
    def _book_to_candidate(book: Book):
        summary = (book.description or "").strip()
        if len(summary) > 240:
            summary = summary[:240] + "..."
        return BookCandidate(
            id=book.id,
            title=book.title or "",
            author=(book.author or "").replace("^", ", "),
            theme=(book.theme or "").strip(),
            category=(book.category or "").strip(),
            summary=summary,
        )

    @classmethod
    def recommend_books(
        cls,
        message: str,
        profile_summary: str,
        candidate_books: List[Book],
        top_k: int = 5,
    ) -> dict:
        service = cls._get_service()
        top_k = max(1, min(top_k, len(candidate_books) or 1))

        if not candidate_books:
            return {
                "analysis": "후보 도서가 없어 추천을 생성하지 못했습니다.",
                "books": [],
                "reasons": {},
                "provider": "fallback",
                "model": "rule-based",
                "fallback_reason": "no_candidate_books",
            }

        if service is None:
            selected = candidate_books[:top_k]
            return {
                "analysis": "AI 연결이 비활성 상태여서 기본 우선순위 추천을 제공합니다.",
                "books": selected,
                "reasons": {book.id: "기본 우선순위 기준 추천입니다." for book in selected},
                "provider": "fallback",
                "model": "rule-based",
                "fallback_reason": "ai_service_unavailable",
            }

        persona_id, persona_name, persona_instruction, tone_rule = cls._classify_recommend_persona(
            message=message or "",
            profile_summary=profile_summary or "",
        )
        guided_message = cls._build_guided_recommend_message(
            raw_message=message or "",
            persona_id=persona_id,
            persona_name=persona_name,
            persona_instruction=persona_instruction,
            tone_rule=tone_rule,
        )

        request = RecommendRequest(
            user_message=guided_message,
            profile_summary=profile_summary or "",
            candidates=[cls._book_to_candidate(book) for book in candidate_books],
            top_k=top_k,
        )
        result = service.recommend(request)
        meta = service.get_last_call_meta("recommend")

        book_map = {book.id: book for book in candidate_books}
        selected_books = [book_map[book_id] for book_id in result.recommended_ids if book_id in book_map]
        if not selected_books:
            selected_books = candidate_books[:top_k]

        return {
            "analysis": result.analysis,
            "books": selected_books[:top_k],
            "reasons": result.reasons,
            "provider": meta.get("provider", "fallback"),
            "model": meta.get("model", "rule-based"),
            "fallback_reason": meta.get("fallback_reason"),
            "provider_attempts": meta.get("provider_attempts"),
            "persona_id": persona_id,
            "persona_name": persona_name,
        }

    @classmethod
    def _classify_recommend_persona(
        cls,
        message: str,
        profile_summary: str,
    ) -> Tuple[str, str, str, str]:
        normalized = re.sub(r"\s+", "", (message or "").lower())
        profile_norm = re.sub(r"\s+", "", (profile_summary or "").lower())

        def has_any(tokens: List[str]) -> bool:
            return any(token in normalized for token in tokens)

        emotional_tokens = ["우울", "불안", "지친", "힘들", "위로", "힐링", "외롭", "상처", "감정", "마음"]
        beginner_tokens = ["처음", "입문", "초보", "쉽게", "쉬운", "가볍게", "부담없는", "부담없"]
        deep_tokens = ["깊이", "심오", "철학", "사유", "비판", "통찰", "밀도", "본질", "고전"]
        practical_tokens = ["실천", "적용", "습관", "루틴", "실무", "현업", "바로", "당장", "행동", "방법"]
        balanced_tokens = ["균형", "골고루", "두루", "다양", "폭넓", "무난", "취향을모르", "추천좀"]
        polite_tokens = ["해주세요", "해주실", "부탁", "감사", "드립니다", "있을까요"]
        casual_tokens = ["해줘", "추천해줘", "골라줘", "알려줘", "해줄래"]

        persona_id = "taste_curator"
        if has_any(emotional_tokens):
            persona_id = "emotion_mate"
        elif has_any(beginner_tokens):
            persona_id = "beginner_guide"
        elif has_any(deep_tokens):
            persona_id = "deep_curator"
        elif has_any(practical_tokens):
            persona_id = "practical_coach"
        elif has_any(balanced_tokens):
            persona_id = "balanced_advisor"
        elif any(token in profile_norm for token in ["초보", "입문", "가벼운", "쉬운글"]):
            persona_id = "beginner_guide"

        tone_rule = "자연스럽고 친근한 반말형 존중 톤"
        if has_any(polite_tokens):
            tone_rule = "정중한 존댓말 톤"
        elif has_any(casual_tokens):
            tone_rule = "친근한 반말 톤(무례하지 않게)"

        persona = cls._recommend_persona_profiles.get(
            persona_id, cls._recommend_persona_profiles["taste_curator"]
        )
        persona_name = str(persona.get("name", "취향 저격 큐레이터"))
        persona_instruction = str(
            persona.get("instruction", "사용자 요청과 독서 성향의 공통 분모를 우선 반영해 추천할 것")
        )
        return persona_id, persona_name, persona_instruction, tone_rule

    @classmethod
    def _build_guided_recommend_message(
        cls,
        raw_message: str,
        persona_id: str,
        persona_name: str,
        persona_instruction: str,
        tone_rule: str,
    ) -> str:
        guide = (
            "[추천 페르소나]\n"
            f"- persona_id: {persona_id}\n"
            f"- persona_name: {persona_name}\n"
            f"- persona_rule: {persona_instruction}\n"
            f"- tone_rule: {tone_rule}\n\n"
            "[출력 가드]\n"
            "- 사용자가 요청한 상황/감정/주제를 직접 반영한 도서만 추천할 것\n"
            "- 추천 멘트는 고정 문구 반복 없이 매 요청마다 다르게 작성할 것\n"
        )
        return f"{guide}[사용자 원문]\n{raw_message}".strip()

    @classmethod
    def chat_with_user(
        cls,
        user_message: str,
        profile_summary: str = "",
        recent_dialogue: str = "",
        context_note: str = "",
    ) -> dict:
        service = cls._get_service()
        if service is None:
            return {
                "reply": (
                    "그렇게 느낄 수 있어요. 지금 마음을 기준으로 차분히 정리해볼게요. "
                    "원하면 다음 대화에서 조금 더 구체적으로 도와드릴게요."
                ),
                "provider": "fallback",
                "model": "rule-based",
                "fallback_reason": "ai_service_unavailable",
            }

        reply = service.chat_reply(
            user_message=user_message,
            profile_summary=profile_summary or "",
            recent_dialogue=recent_dialogue or "",
            context_note=context_note or "",
        )
        meta = service.get_last_call_meta("chat")
        return {
            "reply": reply,
            "provider": meta.get("provider", "fallback"),
            "model": meta.get("model", "rule-based"),
            "fallback_reason": meta.get("fallback_reason"),
            "provider_attempts": meta.get("provider_attempts"),
        }

    @classmethod
    def compare_books(
        cls,
        profile_summary: str,
        books: List[Book],
        base_fit_scores: Optional[Dict[int, float]] = None,
    ) -> dict:
        service = cls._get_service()

        if len(books) < 2:
            return {
                "winner_book_id": books[0].id if books else 0,
                "summary": "비교할 도서가 충분하지 않습니다.",
                "insights": {},
                "provider": "fallback",
                "model": "rule-based",
            }

        if service is None:
            return cls._fallback_compare(books, base_fit_scores)

        request = CompareRequest(
            profile_summary=profile_summary or "",
            books=[cls._book_to_candidate(book) for book in books],
        )
        result = service.compare(request)
        meta = service.get_last_call_meta("compare")

        ai_insight_map = {item.book_id: item for item in result.insights}
        insight_payload: Dict[int, dict] = {}
        for book in books:
            ai_item = ai_insight_map.get(book.id)
            ai_score = float(ai_item.fit_score) if ai_item else 0.0
            base_score = float((base_fit_scores or {}).get(book.id, ai_score))
            blended_score = round((base_score * 0.7) + (ai_score * 0.3), 2)
            insight_payload[book.id] = {
                "ai_fit_score": round(ai_score, 2),
                "blended_fit_score": blended_score,
                "pros": ai_item.pros if ai_item else ["성향 접점이 있습니다."],
                "cons": ai_item.cons if ai_item else ["세부 취향에서 편차가 있습니다."],
            }

        winner_id = result.winner_book_id
        if winner_id not in insight_payload:
            winner_id = max(insight_payload.items(), key=lambda item: item[1]["blended_fit_score"])[0]

        return {
            "winner_book_id": winner_id,
            "summary": result.summary,
            "insights": insight_payload,
            "provider": meta.get("provider", "fallback"),
            "model": meta.get("model", "rule-based"),
        }

    @classmethod
    def _fallback_compare(
        cls,
        books: List[Book],
        base_fit_scores: Optional[Dict[int, float]] = None,
    ) -> dict:
        base_fit_scores = base_fit_scores or {}
        insights: Dict[int, dict] = {}
        for index, book in enumerate(books):
            base_score = float(base_fit_scores.get(book.id, max(50.0, 80.0 - index * 5.0)))
            insights[book.id] = {
                "ai_fit_score": round(base_score, 2),
                "blended_fit_score": round(base_score, 2),
                "pros": ["핵심 주제가 명확합니다.", "독서 성향과 일정 부분 일치합니다."],
                "cons": ["세부 선호 축에서 차이가 있을 수 있습니다."],
            }
        winner_id = max(insights.items(), key=lambda item: item[1]["blended_fit_score"])[0]
        return {
            "winner_book_id": winner_id,
            "summary": "AI 호출 실패로 기본 비교 규칙을 사용했습니다.",
            "insights": insights,
            "provider": "fallback",
            "model": "rule-based",
        }

    @classmethod
    def discuss_book(
        cls,
        topic: str,
        user_message: str,
        context_chunks: List[str],
        recent_dialogue: str = "",
        use_web_search: bool = False,
        web_search_max_uses: int = 1,
        preset_persona_id: Optional[str] = None,
        persona_locked: bool = False,
    ) -> dict:
        service = cls._get_service()
        current_question = cls._extract_current_discussion_question(user_message)
        question_case = cls._classify_discussion_case(current_question, topic=topic)
        persona_id, persona_name, locked = cls._resolve_discussion_persona(
            current_question=current_question,
            raw_message=user_message,
            question_case=question_case,
            preset_persona_id=preset_persona_id,
            preset_locked=persona_locked,
        )
        if service is None:
            return {
                "stance": "중립",
                "answer": "현재는 AI 연결이 비활성 상태입니다. 저장된 도서 정보를 기준으로 핵심 쟁점을 먼저 정리해보세요.",
                "references": context_chunks[:3],
                "provider": "fallback",
                "model": "rule-based",
                "persona_id": persona_id,
                "persona_name": persona_name,
                "persona_locked": locked,
                "web_search_used": False,
                "web_search_reference_count": 0,
            }

        request = DiscussRequest(
            topic=topic,
            user_message=current_question,
            recent_dialogue=recent_dialogue,
            current_question=current_question,
            question_case=question_case,
            persona_name=persona_name,
            persona_instruction=cls._build_discussion_persona_instruction(persona_id),
            context_chunks=context_chunks[:6],
            use_web_search=use_web_search,
            web_search_max_uses=web_search_max_uses,
        )
        result = service.discuss(request)
        meta = service.get_last_call_meta("discuss")
        normalized_refs = cls._normalize_discussion_references(result.references, context_chunks)

        return {
            "stance": result.stance,
            "answer": result.answer,
            "references": normalized_refs,
            "provider": meta.get("provider", "fallback"),
            "model": meta.get("model", "rule-based"),
            "persona_id": persona_id,
            "persona_name": persona_name,
            "persona_locked": locked,
            "web_search_used": str(meta.get("web_search_used", "false")).lower() == "true",
            "web_search_reference_count": int(str(meta.get("web_search_reference_count", "0")) or "0"),
        }

    @classmethod
    def _normalize_discussion_persona_id(cls, persona_id: Optional[str]) -> Optional[str]:
        value = str(persona_id or "").strip().lower()
        if not value:
            return None
        return value if value in cls._discussion_persona_profiles else None

    @classmethod
    def _resolve_discussion_persona(
        cls,
        current_question: str,
        raw_message: str,
        question_case: str,
        preset_persona_id: Optional[str] = None,
        preset_locked: bool = False,
    ) -> Tuple[str, str, bool]:
        normalized = cls._normalize_discussion_persona_id(preset_persona_id)
        if normalized:
            profile = cls._discussion_persona_profiles.get(
                normalized, cls._discussion_persona_profiles["balanced_moderator"]
            )
            return normalized, str(profile.get("name", "균형 토론 파트너")), True

        auto_id, auto_name = cls._classify_discussion_persona(
            current_question=current_question,
            raw_message=raw_message,
            question_case=question_case,
        )
        return auto_id, auto_name, bool(preset_locked and auto_id)

    @classmethod
    def _classify_discussion_persona(
        cls,
        current_question: str,
        raw_message: str,
        question_case: str,
    ) -> Tuple[str, str]:
        merged = f"{raw_message or ''}\n{current_question or ''}"
        normalized = re.sub(r"\s+", "", merged.lower())

        emotional_tokens = ["힘들", "불안", "우울", "위로", "외로", "무서", "버겁", "지친", "눈물", "상처"]
        critical_tokens = ["근거", "논리", "반박", "오류", "모순", "비판", "타당", "검증", "팩트", "전제"]
        practical_tokens = ["실천", "적용", "방법", "루틴", "계획", "오늘", "당장", "행동", "어떻게해야"]
        summary_tokens = ["요약", "핵심", "정리", "한줄", "짧게", "간단히", "포인트"]
        beginner_tokens = ["쉽게", "초보", "입문", "처음", "기초", "헷갈", "이해가안", "어려워"]
        polite_tokens = ["해주세요", "해주실", "부탁", "감사", "죄송", "드립니다"]

        def has_any(tokens: List[str]) -> bool:
            return any(token in normalized for token in tokens)

        # 텍스트 신호 우선
        if has_any(emotional_tokens) or question_case == "emotional_support":
            persona_id = "empathetic_mate"
        elif has_any(critical_tokens) or question_case in {"criticism", "comparison"}:
            persona_id = "critical_analyst"
        elif has_any(practical_tokens) or question_case in {"practical_application", "reading_order"}:
            persona_id = "practical_coach"
        elif has_any(summary_tokens) or question_case in {"summary", "key_points"}:
            persona_id = "concise_summarizer"
        elif has_any(beginner_tokens) or question_case in {"clarification", "definition", "difficulty_level", "age_suitability"}:
            persona_id = "beginner_guide"
        else:
            persona_id = "balanced_moderator"

        # 화법/말투 보정: 공손 요청은 공감형/입문형이 더 자연스러울 때 우선
        if has_any(polite_tokens) and persona_id in {"critical_analyst", "balanced_moderator"}:
            persona_id = "beginner_guide"

        profile = cls._discussion_persona_profiles.get(
            persona_id, cls._discussion_persona_profiles["balanced_moderator"]
        )
        return persona_id, str(profile.get("name", "균형 토론 파트너"))

    @classmethod
    def _build_discussion_persona_instruction(cls, persona_id: str) -> str:
        profile = cls._discussion_persona_profiles.get(
            persona_id, cls._discussion_persona_profiles["balanced_moderator"]
        )
        instruction = str(profile.get("instruction", "")).strip()
        style = str(profile.get("style", "")).strip()
        if instruction and style:
            return f"{instruction} / {style}"
        return instruction or style or "질문 의도에 직접 답하고 맥락을 유지할 것"

    @staticmethod
    def _extract_current_discussion_question(message: str) -> str:
        if not message:
            return ""
        marker = "[현재 사용자 메시지]"
        idx = message.rfind(marker)
        if idx >= 0:
            extracted = message[idx + len(marker) :].strip()
            if extracted:
                return extracted
        return message.strip()

    @classmethod
    def _remove_repeated_discussion_tail(cls, text: str) -> str:
        cleaned = (text or "").strip()
        for pattern in cls._discussion_repeated_tail_patterns:
            cleaned = pattern.sub("", cleaned)
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
        return cleaned

    @classmethod
    def _strip_discussion_meta_leakage(cls, text: str) -> str:
        cleaned = (text or "").strip()
        if not cleaned:
            return ""

        blocked_patterns = [
            r"\[사전 도서 분석 노트\].*?(?=(?:\n|$))",
            r"\[근거 컨텍스트\].*?(?=(?:\n|$))",
            r"\[페르소나 라우팅\].*?(?=(?:\n|$))",
            r"질문하신[^\.!?。\n]*관점에서 보면[^\.!?。\n]*[\.!?。]?",
            r"근거 문맥에서는[^\.!?。\n]*[\.!?。]?",
            r"라는 흐름이 보입니다[^\.!?。\n]*[\.!?。]?",
            r"원하시면 다음 답변에서[^\.!?。\n]*[\.!?。]?",
            r"참고 근거[:：][^\.!?。\n]*[\.!?。]?",
            r"사전 분석 요약[:：][^\.!?。\n]*[\.!?。]?",
            r"웹 근거 활용 여부[:：][^\.!?。\n]*[\.!?。]?",
            r"질문 의도에 직접 답하고[^\.!?。\n]*[\.!?。]?",
            r"중립적이고 자연스러운 말투[^\.!?。\n]*[\.!?。]?",
            r"페르소나[^\.!?。\n]*[\.!?。]?",
            r"persona_[a-z_]+",
            r"balanced_moderator",
            r"critical_analyst",
            r"beginner_guide",
            r"practical_coach",
            r"concise_summarizer",
            r"empathetic_mate",
        ]

        for pattern in blocked_patterns:
            cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE | re.DOTALL)

        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
        return cleaned

    @staticmethod
    def _split_to_sentences(text: str) -> List[str]:
        if not text:
            return []
        compact = re.sub(r"\s+", " ", text).strip()
        if not compact:
            return []
        parts = re.split(r"(?<=[\.!?。！？])\s+", compact)
        sentences = [part.strip() for part in parts if part and part.strip()]
        if not sentences and compact:
            return [compact]
        return sentences

    @classmethod
    def _classify_discussion_case(cls, question: str, topic: str = "") -> str:
        normalized = re.sub(r"\s+", "", (question or "").lower())
        if not normalized:
            return "general"

        if any(
            token in normalized
            for token in [
                "의존하도록",
                "의존하게",
                "나없이는",
                "심리를이용",
                "우위에",
                "종속",
                "조종",
                "통제",
            ]
        ):
            return "manipulative_relation"
        if any(token in normalized for token in ["이해가안", "이해안", "헷갈", "어려운부분", "모르겠", "잘안와닿"]):
            return "clarification"
        if any(token in normalized for token in ["연령", "나이", "학년", "청소년", "어린이", "초등", "중학생", "고등학생"]):
            return "age_suitability"
        if any(token in normalized for token in ["난이도", "어려", "쉬운", "입문", "초보"]):
            return "difficulty_level"
        if any(token in normalized for token in ["요약", "줄거리", "핵심정리", "한줄", "간단히정리", "핵심내용", "쉽게설명"]):
            return "summary"
        if any(token in normalized for token in ["핵심포인트", "중요포인트", "핵심키워드", "포인트", "중요하게말", "가장중요", "눈여겨"]):
            return "key_points"
        if any(token in normalized for token in ["라고생각", "내생각", "같아", "같아요", "거든", "라고봐", "라고느껴"]):
            return "opinion_statement"
        if any(token in normalized for token in ["해석", "의미", "상징", "메시지", "어떻게봐", "생각해볼", "생각해볼만"]):
            return "interpretation"
        if any(token in normalized for token in ["의도", "왜썼", "목적", "저자생각", "저자가", "말하려"]):
            return "author_intent"
        if any(token in normalized for token in ["장점", "단점", "주의점", "한계", "아쉬운점"]):
            return "pros_cons"
        if any(token in normalized for token in ["비판", "반박", "문제점", "약점"]):
            return "criticism"
        if any(token in normalized for token in ["비교", "차이", "대비", "vs"]):
            return "comparison"
        if cls._is_preference_question(question):
            return "preference"
        if any(token in normalized for token in ["어떻게적용", "실천", "실생활", "방법", "습관", "행동"]):
            return "practical_application"
        if any(token in normalized for token in ["읽는순서", "순서", "먼저읽", "다음읽"]):
            return "reading_order"
        if any(token in normalized for token in ["우울", "불안", "힘들", "위로", "공감", "버거"]):
            return "emotional_support"
        if any(token in normalized for token in ["엄마", "아빠", "부모", "친구", "우정", "연애", "대인관계"]):
            return "relation_theme"
        if any(token in normalized for token in ["정의", "뜻", "무슨의미", "설명해줘"]):
            return "definition"
        return "general"

    @classmethod
    def _build_discussion_case_instruction(cls, question_case: str) -> str:
        case_guides = {
            "manipulative_relation": "의존/우위/심리이용 표현은 완곡화하지 말고, 조종/통제/종속 의미를 정확히 설명한 뒤 위험성을 짧게 덧붙일 것",
            "clarification": "질문이 모호하면 임의 해석으로 단정하지 말고, 확인 질문 1~2개로 먼저 범위를 좁힐 것",
            "age_suitability": "최소 권장 연령대를 먼저 제시하고, 근거 2개와 예외 1개를 짧게 덧붙일 것",
            "difficulty_level": "독자 수준(입문/중급/심화)을 명시하고 이유를 2문장으로 설명할 것",
            "summary": "핵심 요약을 먼저 말하고, 세부 포인트는 최대 2개만 제시할 것",
            "key_points": "핵심 포인트 3개를 번호 없이 간결하게 제시할 것",
            "opinion_statement": "사용자 의견에 먼저 반응하고, 왜 그렇게 느낄 수 있는지 인정한 뒤 책의 관점을 연결할 것",
            "interpretation": "해석 관점을 1개로 좁히고, 근거 문장을 연결해 설명할 것",
            "author_intent": "저자 의도를 단정하지 말고 본문 근거 기반으로 추론해 제시할 것",
            "pros_cons": "장점 2개와 주의/한계 1개를 균형 있게 제시할 것",
            "criticism": "문제 지점을 짚고 대안 관점 1개를 함께 제시할 것",
            "comparison": "공통점/차이점/결론 순서로 3줄 이내 답할 것",
            "preference": "둘 중 선택 요청이면 첫 문장에 결론부터 제시하고 기준을 설명할 것",
            "practical_application": "오늘 바로 실행 가능한 행동 1~2개로 답변할 것",
            "reading_order": "읽기 순서를 단계형으로 제시하고 각 단계 목적을 짧게 설명할 것",
            "emotional_support": "공감 한 문장 후, 부담 적은 읽기 접근법을 제시할 것",
            "relation_theme": "관계 맥락에서 적용 가능한 대화/행동 포인트를 제시할 것",
            "definition": "용어를 한 문장으로 정의하고 쉬운 예시를 1개 붙일 것",
            "general": "질문 의도를 먼저 한 줄로 확인하고 핵심 답을 직접 제시할 것",
        }
        return case_guides.get(question_case, case_guides["general"])

    @classmethod
    def _build_discussion_case_examples(cls, question_case: str) -> List[str]:
        case_examples = {
            "manipulative_relation": ["상대를 나에게 의존하게 하라는 말이 무슨 의미야?", "상대가 나 없이는 못하게 하라는 건 어떤 뜻이야?"],
            "clarification": ["이 책에서 이해가 안 가는 부분이 있어", "어디부터 이해하면 좋을지 모르겠어"],
            "age_suitability": ["이 책은 최소 어느 나이대부터 읽기 좋아?", "중학생이 읽어도 괜찮을까?"],
            "difficulty_level": ["입문자가 읽기 어려워?", "난이도가 어느 정도야?"],
            "summary": ["핵심만 짧게 요약해줘", "줄거리 3줄로 정리해줘"],
            "key_points": ["중요 포인트만 알려줘", "핵심 키워드 3개만 뽑아줘"],
            "opinion_statement": ["나는 이 책 주장에 완전히 동의하진 않아", "나는 오히려 성공한 사람이 더 행복하다고 생각해"],
            "interpretation": ["이 장면은 어떻게 해석하는 게 맞아?", "메시지를 한 문장으로 보면 뭐야?"],
            "author_intent": ["저자는 왜 이렇게 썼을까?", "이 부분의 의도가 뭐라고 봐?"],
            "pros_cons": ["장점이랑 단점 같이 알려줘", "읽기 전에 주의할 점 있어?"],
            "criticism": ["이 주장 문제점은 뭐야?", "비판적으로 보면 약한 지점이 어디야?"],
            "comparison": ["A 관점과 B 관점 차이가 뭐야?", "둘을 비교하면 뭐가 달라?"],
            "preference": ["둘 중 뭐가 더 나아?", "지금 내 상황엔 어느 쪽을 선택할까?"],
            "practical_application": ["실생활에 어떻게 적용해?", "오늘 당장 할 수 있는 실천법 알려줘"],
            "reading_order": ["어떤 순서로 읽는 게 좋아?", "먼저 읽어야 할 파트가 있어?"],
            "emotional_support": ["요즘 불안한데 이 책이 도움이 될까?", "힘든 상황에서 어떻게 읽으면 좋아?"],
            "relation_theme": ["친구 관계에 적용할 만한 포인트가 있어?", "엄마랑 갈등 있을 때 참고될까?"],
            "definition": ["이 개념 뜻이 정확히 뭐야?", "쉽게 설명하면 어떤 의미야?"],
            "general": ["너는 이 내용이 괜찮다고 봐?", "이 주장에 대해 어떻게 생각해?"],
        }
        return case_examples.get(question_case, case_examples["general"])

    @classmethod
    def _build_guided_discussion_message(
        cls,
        raw_message: str,
        current_question: str,
        question_case: str,
        persona_id: str,
        persona_name: str,
        persona_locked: bool,
    ) -> str:
        instruction = cls._build_discussion_case_instruction(question_case)
        persona_instruction = cls._build_discussion_persona_instruction(persona_id)
        guide_lines = [
            "아래 추가 지시는 답변에 드러내지 말고 내부적으로만 반영하세요.",
            f"현재 질문 유형은 '{question_case}'입니다.",
            instruction,
            f"답변 톤은 '{persona_name}' 스타일로 유지하세요.",
            persona_instruction,
            "질문과 직접 관련 없는 일반론, 메타 설명, 내부 규칙 설명은 쓰지 마세요.",
            "사용자에게는 바로 답변만 자연스럽게 전달하세요.",
        ]
        return f"{raw_message}\n\n" + "\n".join(guide_lines)

    @classmethod
    def _is_generic_disclaimer_sentence(cls, sentence: str) -> bool:
        normalized = re.sub(r"\s+", "", (sentence or ""))
        if not normalized:
            return False

        hard_block_phrases = [
            "다만이러한접근법이모든상황에적합한것은아니며",
            "하지만이러한관점이모든상황에적합한것은아니며",
            "이책이제시하는통찰은새로울수있지만",
            "모든상황에일괄적으로적용하기는어려울것",
            "모든상황에일괄적용하기는어려울것",
            "선별적으로활용하는것이중요",
        ]
        if any(phrase in normalized for phrase in hard_block_phrases):
            return True

        has_context_variance = any(
            token in normalized
            for token in [
                "모든상황",
                "상황에적합",
                "상황에따라",
                "상황과관계에따라",
            ]
        )
        has_values = any(token in normalized for token in ["가치관", "개인의가치관"])
        has_apply_variance = any(
            token in normalized
            for token in [
                "다르게적용",
                "적용될수",
                "달라질수",
                "달라질것",
                "다르게활용",
                "활용해야",
                "활용하는",
                "일괄적으로적용",
                "일괄적용",
                "선별적으로활용",
            ]
        )
        if has_context_variance and has_values and has_apply_variance:
            return True

        has_generic_difficulty = any(token in normalized for token in ["어려울것", "어렵", "곤란"])
        if has_context_variance and has_apply_variance and has_generic_difficulty:
            return True

        return False

    @classmethod
    def _strip_generic_disclaimer_sentences(cls, text: str) -> str:
        sentences = cls._split_to_sentences(text)
        if not sentences:
            return ""
        filtered = [sentence for sentence in sentences if not cls._is_generic_disclaimer_sentence(sentence)]
        if not filtered:
            return ""
        return " ".join(filtered).strip()

    @classmethod
    def _is_preference_question(cls, question: str) -> bool:
        normalized = re.sub(r"\s+", "", (question or ""))
        if not normalized:
            return False
        # '어느 나이대/어느 시기' 같은 일반 의문문 오탐을 막기 위해
        # 비교/선택 의도가 분명한 표현이 있을 때만 선택형으로 간주한다.
        strong_preference_tokens = [
            "둘중",
            "둘중에",
            "중어떤",
            "중에서",
            "뭐가더",
            "무엇이더",
            "어느게더",
            "더괜찮",
            "더나",
            "더낫",
            "추천해",
            "골라",
            "선택해",
        ]
        return any(token in normalized for token in strong_preference_tokens)

    @classmethod
    def _has_direct_preference_resolution(cls, answer: str) -> bool:
        normalized = re.sub(r"\s+", "", (answer or ""))
        if not normalized:
            return False
        decision_tokens = [
            "더괜찮",
            "더낫",
            "추천",
            "우선",
            "선택",
            "고르",
        ]
        return any(token in normalized for token in decision_tokens)

    @classmethod
    def _build_preference_clarification_answer(cls) -> str:
        return (
            "질문하신 건 둘 중 어떤 내용이 더 괜찮은지 고르는 요청으로 이해했어요.\n"
            "지금 메시지에는 비교할 두 내용이 명확히 보이지 않아 바로 하나를 단정하기는 어려워요.\n"
            "비교할 문장 두 개만 붙여주시면, 하나를 명확히 고르고 이유까지 짧게 정리해드릴게요."
        )

    @classmethod
    def _infer_min_age_label_from_context(cls, topic: str, context_chunks: List[str]) -> str:
        joined = " ".join([topic or ""] + list(context_chunks or []))
        normalized = re.sub(r"\s+", "", joined.lower())
        if any(token in normalized for token in ["아동", "어린이", "그림책", "초등"]):
            return "초등 고학년"
        if any(token in normalized for token in ["청소년", "학교", "학생"]):
            return "중학생"
        if any(token in normalized for token in ["폭력", "범죄", "자살", "트라우마", "죽", "잔혹", "성적", "전쟁"]):
            return "고등학생"
        if any(token in normalized for token in ["직장", "경영", "재테크", "육아", "부부", "정치", "철학"]):
            return "성인"
        return "중학생"

    @classmethod
    def _is_case_aligned_answer(cls, question_case: str, answer: str) -> bool:
        normalized = re.sub(r"\s+", "", (answer or "").lower())
        if not normalized:
            return False
        case_tokens = {
            "manipulative_relation": ["의존", "우위", "심리", "조종", "통제", "종속", "권력", "위험", "건강하지", "비윤리"],
            "clarification": ["어떤부분", "어느부분", "문장", "장면", "구절", "챕터", "페이지", "예시", "어디가"],
            "age_suitability": ["연령", "나이", "학년", "청소년", "성인", "초등", "중학생", "고등학생"],
            "difficulty_level": ["난이도", "입문", "초보", "중급", "심화", "어렵", "쉽"],
            "summary": ["요약", "핵심", "정리"],
            "key_points": ["핵심", "포인트", "기준"],
            "opinion_statement": ["그럴수", "그렇게볼", "현실", "다만", "행복", "성공"],
            "interpretation": ["해석", "의미", "관점", "메시지"],
            "author_intent": ["의도", "목적", "저자"],
            "pros_cons": ["장점", "주의", "한계", "단점"],
            "criticism": ["문제", "한계", "비판", "대안"],
            "comparison": ["비교", "차이", "공통", "기준"],
            "preference": ["추천", "더", "우선", "선택"],
            "practical_application": ["실천", "적용", "방법", "행동"],
            "reading_order": ["순서", "먼저", "다음", "단계"],
            "emotional_support": ["공감", "부담", "천천히", "감정"],
            "relation_theme": ["관계", "대화", "경계", "소통", "우정", "연애"],
            "definition": ["정의", "뜻", "의미", "예시"],
            "general": [],
        }
        required = case_tokens.get(question_case, [])
        if not required:
            return True
        return any(token in normalized for token in required)

    @classmethod
    def _has_manipulative_meaning_denial(cls, answer: str) -> bool:
        normalized = re.sub(r"\s+", "", (answer or ""))
        if not normalized:
            return False
        denial_phrases = [
            "의미하는것은아닙니다",
            "뜻은아닙니다",
            "종속시키는것을의미하는것은아닙니다",
            "이용하거나종속시키는것을의미하는것은아닙니다",
        ]
        has_denial = any(phrase in normalized for phrase in denial_phrases)
        has_manipulative_signal = any(
            token in normalized for token in ["의존", "심리", "우위", "종속", "조종", "통제"]
        )
        return has_denial and has_manipulative_signal

    @classmethod
    def _build_case_aligned_fallback_answer(
        cls,
        question_case: str,
        current_question: str,
        topic: str,
        context_chunks: List[str],
    ) -> str:
        question = cls._extract_current_discussion_question(current_question)
        quoted_terms = re.findall(r"[\"'“”‘’]([^\"'“”‘’]{2,40})[\"'“”‘’]", question or "")
        focus_term = quoted_terms[0].strip() if quoted_terms else ""
        evidence = " ".join(str(chunk or "").strip() for chunk in context_chunks[:2] if str(chunk or "").strip())
        evidence = re.sub(r"\[(사전 도서 분석 노트|근거 컨텍스트|페르소나 라우팅)\]\s*", "", evidence)
        evidence = re.sub(r"(도서 정보|토론 주제|핵심 맥락|답변 방향|페르소나|페르소나 지침|참고 근거|사전 분석 요약|웹 근거 활용 여부)\s*:\s*", "", evidence)
        evidence = re.sub(r"\([^)]*balanced_moderator[^)]*\)", "", evidence)
        evidence = re.sub(r"[^\.!?。\n]*를 바탕으로 진행하는 토론입니다[\.!?。]?", " ", evidence)
        evidence = re.sub(r"이번 대화에서는[^\n]*", " ", evidence)
        evidence = re.sub(r"참고 배경은[^\n]*", " ", evidence)
        evidence = re.sub(r"답변은[^\n]*방향으로 정리합니다[\.!?。]?", " ", evidence)
        evidence = re.sub(r"질문 의도에 직접 답하고[^\n]*", " ", evidence)
        evidence = re.sub(r"중립적이고 자연스러운 말투[^\n]*", " ", evidence)
        evidence = re.sub(r"\s+", " ", evidence).strip(" -\n\t")
        evidence = evidence[:160].rstrip() + "..." if len(evidence) > 160 else evidence
        topic_label = "이 책"
        key_term = focus_term or "핵심 개념"

        if question_case == "manipulative_relation":
            return (
                "문장 그대로 해석하면, 상대를 심리적으로 의존시키고 관계의 우위를 확보하라는 조작적 전략을 뜻합니다.\n"
                "즉 상대가 나 없이는 결정하기 어렵게 만들어 주도권을 쥐려는 통제형 관계 방식에 가깝습니다.\n"
                "이 방식은 신뢰와 자율성을 해치기 쉬워 건강한 관계 기준에서는 권장하기 어렵습니다."
            )
        if question_case == "clarification":
            return (
                "좋아요, 먼저 어느 부분이 막히는지 짚으면 훨씬 정확하게 도와드릴 수 있어요.\n"
                "헷갈린 문장이나 장면 1개만 그대로 붙여주실래요? 가능하면 챕터/페이지도 같이 알려주세요.\n"
                "그 부분을 기준으로 핵심 뜻, 왜 헷갈리는지, 어떻게 읽으면 되는지 3줄로 정리해드릴게요."
            )
        if question_case == "interpretation":
            target = key_term
            return (
                f"여기서 '{target}'는 낱말 하나로 보기보다 이 책 전체 맥락 안에서 읽는 편이 정확합니다.\n"
                f"특히 '{evidence or '책 전반에서 반복되는 문제의식'}'을 보면, 이 표현은 저자의 핵심 관점을 압축해 보여주는 장치에 가깝습니다.\n"
                "그래서 단순 정의보다, 이 표현이 독자에게 어떤 질문을 남기는지까지 같이 생각해보는 게 좋습니다."
            )
        if question_case == "author_intent":
            return (
                "저자는 이 책을 통해 독자가 단순히 내용을 이해하는 데서 멈추지 않고, 자기 기준으로 다시 생각해보게 하려는 것으로 보입니다.\n"
                "책 전체 흐름을 보면 결론을 밀어붙이기보다, 중요한 문제의식을 계속 환기하는 쪽에 가깝습니다.\n"
                "즉 저자의 핵심 의도는 정답 제시보다는, 무엇을 붙잡고 읽어야 하는지 독자 스스로 선별하게 만드는 데 있습니다."
            )
        if question_case == "key_points":
            return (
                "이 책에서 눈여겨볼 지점은 크게 세 가지입니다.\n"
                "첫째는 저자가 반복해서 붙드는 핵심 문제의식이고, 둘째는 그것을 뒷받침하는 장면이나 설명입니다.\n"
                "셋째는 그 메시지가 결국 독자에게 어떤 판단이나 태도 변화를 요구하는지입니다."
            )
        if question_case == "opinion_statement":
            return (
                "그렇게 느낄 수 있어요. 현실에서는 성공한 사람이 더 안정적이고 만족스러워 보이는 경우가 많으니까요.\n"
                "다만 이 책은 행복을 성과의 결과라기보다, 삶을 받아들이고 해석하는 태도와 기준의 문제로 더 가깝게 봅니다.\n"
                "그래서 성공이 곧 행복인지보다, 성공이 없어도 삶을 지탱하는 기준이 무엇인지까지 같이 묻는 책으로 읽는 편이 더 자연스럽습니다."
            )
        if question_case == "criticism":
            return (
                "비판적으로 보면 이 책의 장점은 분명하지만, 설명이 다소 단정적으로 느껴질 수 있는 지점도 있습니다.\n"
                f"특히 '{evidence or '강하게 반복되는 주장'}' 같은 부분은 독자에 따라 다른 해석 가능성을 충분히 열어두지 못한다고 볼 수도 있습니다.\n"
                "그래서 읽을 때는 저자의 관점을 그대로 수용하기보다, 내 경험과 어디서 맞고 어긋나는지 같이 비교해보는 게 좋습니다."
            )
        if question_case == "age_suitability":
            min_age = cls._infer_min_age_label_from_context(topic, context_chunks)
            return (
                f"이 책은 보통 '{min_age} 이상'부터 읽는 걸 권합니다.\n"
                "주제 밀도와 감정 난도가 있어서, 최소한의 배경지식이 있으면 이해가 훨씬 수월합니다.\n"
                "다만 독서 경험이 많은 독자라면 이보다 이른 연령에서도 지도와 함께 읽을 수 있어요."
            )
        if question_case == "difficulty_level":
            return (
                "난이도는 입문~중급 사이로 보는 게 적절합니다.\n"
                "핵심 개념은 어렵지 않지만, 맥락 해석이 필요한 구간이 있어 천천히 읽는 편이 좋습니다.\n"
                "처음 읽는다면 하루 분량을 짧게 끊어 읽으면 부담이 줄어듭니다."
            )
        if question_case == "summary":
            return (
                "처음 읽는 사람 기준으로 요약하면, 이 책은 한 가지 주장만 반복하는 책이라기보다 독자가 스스로 판단 기준을 세우게 만드는 책에 가깝습니다.\n"
                "특히 본문에서 반복해서 강조되는 문제의식이 이 책의 중심 메시지를 가장 잘 보여줍니다.\n"
                "그래서 읽을 때는 정보만 받아들이기보다, 저자가 왜 이 지점을 계속 강조하는지 같이 따라가는 게 중요합니다."
            )
        if question_case == "comparison":
            return (
                "이 책을 비교해서 읽으면 공통적으로 붙드는 문제의식과, 표현 방식의 차이가 함께 보입니다.\n"
                "공통점은 독자에게 어떤 기준을 세우게 한다는 점이고, 차이는 그 기준을 설명하는 사례와 강조점에 있습니다.\n"
                "그래서 두 관점 중 무엇이 더 맞는지보다, 내 상황에 더 직접 연결되는 쪽이 어디인지 보는 게 더 중요합니다."
            )
        if question_case == "preference":
            return cls._build_preference_clarification_answer()
        if question_case == "practical_application":
            return (
                "이 책을 내 일상에 적용하려면 먼저 책에서 가장 마음에 남은 기준이나 문장을 하나만 고르는 게 좋습니다.\n"
                "그다음 오늘 혹은 이번 주에 그 기준을 실제로 써볼 장면을 하나 정해 작게 적용해보세요.\n"
                "이 과정을 거치면 책의 내용이 추상적인 주장보다 실제 선택 기준으로 남기 쉬워집니다."
            )
        if question_case == "reading_order":
            return (
                "이 책은 먼저 전체 흐름을 가볍게 잡고, 그다음 반복해서 나오는 핵심 문장을 체크하는 순서로 읽는 게 좋습니다.\n"
                "두 번째 읽기에서는 저자가 중요하게 다루는 사례나 장면을 중심으로 다시 보면 구조가 더 잘 보입니다.\n"
                "마지막에는 남은 문장 중 내 상황과 가장 직접 연결되는 부분만 추려보면 훨씬 또렷해집니다."
            )
        if question_case == "pros_cons":
            return (
                "장점은 이 책이 독자가 붙잡아야 할 핵심 문제를 비교적 선명하게 드러낸다는 점입니다.\n"
                f"또 다른 장점은 '{evidence or '구체적인 장면과 설명'}'처럼 생각을 이어갈 실마리를 준다는 데 있습니다.\n"
                "다만 설명이 압축적인 편이라면, 배경 맥락을 모르는 독자에게는 다소 추상적으로 느껴질 수 있다는 점은 주의할 필요가 있습니다."
            )
        if question_case == "emotional_support":
            return (
                "지금처럼 마음이 지쳐 있을 때는 책을 완벽히 이해하려 하기보다, 지금 나에게 바로 닿는 문장 하나를 찾는 읽기가 더 도움이 됩니다.\n"
                "이 책도 전체를 한 번에 소화하기보다, 마음이 멈추는 대목부터 천천히 따라가면 훨씬 덜 부담스럽습니다.\n"
                "공감되는 문장을 표시해두고 나중에 다시 보는 방식만으로도 읽기의 밀도가 꽤 달라질 수 있습니다."
            )
        if question_case == "relation_theme":
            return (
                "이 책을 관계 맥락에서 읽으면, 상대를 바꾸는 법보다 내가 어떤 기준으로 반응할지를 점검하게 됩니다.\n"
                "그래서 읽고 나면 상대의 말보다 내 해석과 태도를 먼저 돌아보게 되는 지점이 생깁니다.\n"
                "관계에 적용할 때는 결론을 급히 내리기보다, 어떤 장면에서 이 책의 기준이 실제로 유효한지 살펴보는 게 좋습니다."
            )
        if question_case == "definition":
            return (
                f"여기서 말하는 '{key_term}'은 한 문장으로 정리하면 이 책의 핵심 메시지를 붙잡기 위한 해석의 축에 가깝습니다.\n"
                f"쉽게 말해 '{key_term}'을 기준으로 다른 장면과 설명을 다시 읽어보면 저자가 무엇을 강조하는지 더 또렷하게 보입니다.\n"
                "그래서 이 표현은 단순 용어 설명보다, 책 전체를 읽는 관점을 잡아주는 열쇠처럼 이해하면 좋습니다."
            )
        return (
            "이 질문에서 중요한 건 단정적인 결론보다 내 상황에 맞는 기준을 세우는 일입니다.\n"
            "책의 장면과 근거를 함께 보면 답을 더 현실적으로 가져갈 수 있습니다.\n"
            "그래서 먼저 무엇이 가장 마음에 남았는지 짚어보는 것부터 시작하면 좋습니다."
        )

    @classmethod
    def _build_discussion_filler_lines(cls, current_question: str, topic: str) -> List[str]:
        question = cls._extract_current_discussion_question(current_question)
        query_tokens = cls._extract_query_tokens(question)
        point = query_tokens[0] if query_tokens else (topic or "핵심 포인트")
        templates = [
            f"'{point}'을 떠올리면 먼저 내 상황에서 어떤 기준을 세울지부터 정리해보는 게 좋습니다.",
            "이 책은 단정적인 결론보다 장면과 근거를 연결해 스스로 판단하게 만드는 쪽에 가깝습니다.",
            "같은 질문도 내 상황에 맞춰 한 번 더 좁혀 보면 답이 훨씬 선명해집니다.",
        ]
        return templates

    @classmethod
    def _enforce_discussion_line_count(
        cls,
        answer: str,
        current_question: str,
        topic: str,
        min_lines: int = 3,
        max_lines: int = 4,
    ) -> str:
        sentences = cls._split_to_sentences(answer)

        deduped: List[str] = []
        seen = set()
        for sentence in sentences:
            key = re.sub(r"\s+", " ", sentence)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(sentence)
        sentences = deduped

        if len(sentences) < min_lines:
            fillers = cls._build_discussion_filler_lines(current_question=current_question, topic=topic)
            for line in fillers:
                if len(sentences) >= min_lines:
                    break
                if line not in sentences:
                    sentences.append(line)

        if len(sentences) > max_lines:
            sentences = sentences[:max_lines]

        return "\n".join(sentences).strip()

    @classmethod
    def _postprocess_discussion_answer(cls, answer: str, current_question: str, topic: str) -> str:
        return cls._postprocess_discussion_answer_with_case(
            answer=answer,
            current_question=current_question,
            topic=topic,
            question_case=cls._classify_discussion_case(current_question, topic=topic),
            context_chunks=[],
        )

    @classmethod
    def _postprocess_discussion_answer_with_case(
        cls,
        answer: str,
        current_question: str,
        topic: str,
        question_case: str,
        context_chunks: List[str],
    ) -> str:
        cleaned = cls._remove_repeated_discussion_tail(answer or "")
        cleaned = cls._strip_discussion_meta_leakage(cleaned)
        cleaned = cls._strip_generic_disclaimer_sentences(cleaned)
        if question_case == "manipulative_relation" and cls._has_manipulative_meaning_denial(cleaned):
            cleaned = cls._build_case_aligned_fallback_answer(
                question_case=question_case,
                current_question=current_question,
                topic=topic,
                context_chunks=context_chunks,
            )
        if question_case == "preference" and not cls._has_direct_preference_resolution(cleaned):
            cleaned = cls._build_preference_clarification_answer()
        if cleaned and not cls._is_case_aligned_answer(question_case, cleaned):
            cleaned = cls._build_case_aligned_fallback_answer(
                question_case=question_case,
                current_question=current_question,
                topic=topic,
                context_chunks=context_chunks,
            )
        if not cleaned:
            cleaned = "질문해주신 내용을 기준으로 핵심 근거부터 정리해볼게요."
        return cls._enforce_discussion_line_count(
            answer=cleaned,
            current_question=current_question,
            topic=topic,
            min_lines=3,
            max_lines=4,
        )

    @staticmethod
    def _normalize_discussion_references(raw_references: List[str], context_chunks: List[str]) -> List[str]:
        refs: List[str] = []
        if isinstance(raw_references, list):
            for item in raw_references:
                text = str(item or "").strip()
                if text:
                    refs.append(text[:220])
        if refs:
            return refs[:5]
        fallback = [str(chunk or "").strip()[:220] for chunk in context_chunks[:3] if str(chunk or "").strip()]
        return fallback

    @classmethod
    def _build_discussion_study_note(
        cls,
        book: Book,
        topic: str,
        context_chunks: List[str],
        persona_id: Optional[str],
        include_web_context: bool,
    ) -> str:
        persona_key = cls._normalize_discussion_persona_id(persona_id) or "balanced_moderator"
        persona_profile = cls._discussion_persona_profiles.get(
            persona_key, cls._discussion_persona_profiles["balanced_moderator"]
        )
        persona_name = str(persona_profile.get("name", "균형 토론 파트너"))
        persona_instruction = cls._build_discussion_persona_instruction(persona_key)
        summary_source = " ".join(
            [str(chunk or "").strip() for chunk in context_chunks[:2] if str(chunk or "").strip()]
        )
        summary_source = re.sub(r"\s+", " ", summary_source).strip()
        if len(summary_source) > 240:
            summary_source = summary_source[:240] + "..."

        base_note = (
            "[사전 도서 분석 노트]\n"
            f"핵심 맥락: {summary_source or '기본 메타데이터 기반'}"
        )

        service = cls._get_service()
        if service is None:
            return base_note + "\n추가 맥락: 웹 근거 분석은 현재 생략"

        if not include_web_context:
            return base_note + "\n추가 맥락: 웹 근거 분석은 비활성 설정으로 생략"

        try:
            preflight_request = DiscussRequest(
                topic=f"{book.title} 사전 분석",
                user_message=(
                    f"선택 도서 '{book.title}'를 토론 준비용으로 사전 분석해줘. "
                    f"페르소나='{persona_name}' 기준으로, 최신 웹 근거를 활용해 핵심 쟁점/논점 2~3개를 정리해."
                ),
                context_chunks=context_chunks[:6],
                use_web_search=True,
                web_search_max_uses=1,
            )
            preflight_result = service.discuss(preflight_request)
            preflight_meta = service.get_last_call_meta("discuss")
            web_used = str(preflight_meta.get("web_search_used", "false")).lower() == "true"
            refs = cls._normalize_discussion_references(preflight_result.references, context_chunks)
            refs_text = " | ".join(refs[:3]) if refs else "-"
            analysis_text = cls._remove_repeated_discussion_tail(preflight_result.answer or "")
            analysis_text = re.sub(r"\s+", " ", analysis_text).strip()
            if len(analysis_text) > 260:
                analysis_text = analysis_text[:260] + "..."
            return (
                f"{base_note}\n"
                f"참고 근거: {refs_text}\n"
                f"사전 분석 요약: {analysis_text or '충분한 분석을 생성하지 못했습니다.'}\n"
                f"웹 근거 활용 여부: {'있음' if web_used else '없음'}"
            )
        except Exception:
            return base_note + "\n추가 맥락: 웹 근거 분석은 요청 실패로 생략"

    @classmethod
    def start_discussion_session(
        cls,
        db: Session,
        user_id: int,
        book: Book,
        topic: str,
        first_user_message: str,
        persona_id: Optional[str] = None,
        include_web_context: bool = True,
        max_chunks: int = 6,
    ) -> dict:
        cls._cleanup_discussion_sessions()
        preset_persona_id = cls._normalize_discussion_persona_id(persona_id)

        context_chunks, context_sources = cls.collect_discussion_context(
            book=book,
            include_web_context=include_web_context,
            max_chunks=max_chunks,
        )
        if include_web_context:
            context_sources.append("anthropic:web_search")
        context_chunks = cls._rank_chunks_by_relevance(
            context_chunks=context_chunks,
            query=f"{topic} {first_user_message}",
            top_k=max_chunks,
        )
        study_note = cls._build_discussion_study_note(
            book=book,
            topic=topic,
            context_chunks=context_chunks,
            persona_id=preset_persona_id,
            include_web_context=include_web_context,
        )
        if study_note:
            context_chunks = [study_note] + context_chunks
            context_chunks = context_chunks[:max_chunks]

        discussion_id = str(uuid.uuid4())
        now_ts = time.time()
        session_payload = {
            "user_id": user_id,
            "book_id": book.id,
            "topic": topic,
            "context_chunks": context_chunks,
            "context_sources": context_sources,
            "preset_persona_id": preset_persona_id,
            "history": [],
            "created_at": now_ts,
            "updated_at": now_ts,
        }
        cls._discussion_sessions[discussion_id] = session_payload

        session_row = AIDiscussionSession(
            discussion_id=discussion_id,
            user_id=user_id,
            book_id=book.id,
            topic=topic,
            context_chunks=json.dumps(context_chunks, ensure_ascii=False),
            context_sources=json.dumps(context_sources, ensure_ascii=False),
            conversation_history=json.dumps([], ensure_ascii=False),
            turn_count=0,
        )
        db.add(session_row)
        db.commit()
        db.refresh(session_row)

        answer = cls.discuss_book(
            topic=topic,
            user_message=first_user_message,
            context_chunks=context_chunks,
            use_web_search=include_web_context,
            web_search_max_uses=cls._discussion_web_search_max_uses,
            preset_persona_id=preset_persona_id,
            persona_locked=bool(preset_persona_id),
        )
        cls._append_discussion_turn(
            db=db,
            discussion_id=discussion_id,
            user_message=first_user_message,
            assistant_message=answer.get("answer", ""),
            provider=answer.get("provider", "fallback"),
            model=answer.get("model", "rule-based"),
            persona_id=answer.get("persona_id"),
            persona_name=answer.get("persona_name"),
        )

        answer["discussion_id"] = discussion_id
        answer["context_sources"] = context_sources
        answer["context_chunk_count"] = len(context_chunks)
        answer["used_cached_context"] = False
        return answer

    @classmethod
    def continue_discussion_session(
        cls,
        db: Session,
        discussion_id: str,
        user_id: int,
        user_message: str,
        topic: Optional[str] = None,
        persona_id: Optional[str] = None,
        include_web_context: bool = True,
    ) -> dict:
        cls._cleanup_discussion_sessions()
        session = cls._discussion_sessions.get(discussion_id)
        if not session or int(session.get("user_id", 0)) != int(user_id):
            session = cls._restore_discussion_session_from_db(
                db=db,
                discussion_id=discussion_id,
                user_id=user_id,
            )
            if not session:
                raise ValueError("Discussion session not found")

        resolved_topic = topic or str(session.get("topic") or "")
        context_chunks = list(session.get("context_chunks") or [])
        requested_persona_id = cls._normalize_discussion_persona_id(persona_id)
        preset_persona_id = requested_persona_id or cls._normalize_discussion_persona_id(
            str(session.get("preset_persona_id") or "")
        )
        if requested_persona_id and requested_persona_id != str(session.get("preset_persona_id") or ""):
            session["preset_persona_id"] = requested_persona_id
        augmented_context_chunks = list(context_chunks)

        if include_web_context and "anthropic:web_search" not in (session.get("context_sources") or []):
            session.setdefault("context_sources", []).append("anthropic:web_search")

        recent_turns = session.get("history", [])[-2:]
        recent_dialogue = "\n".join(
            [
                f"사용자: {turn.get('user', '')}\nAI: {turn.get('assistant', '')}"
                for turn in recent_turns
                if turn.get("user") or turn.get("assistant")
            ]
        ).strip()

        answer = cls.discuss_book(
            topic=resolved_topic,
            user_message=user_message,
            context_chunks=augmented_context_chunks,
            recent_dialogue=recent_dialogue,
            use_web_search=include_web_context,
            web_search_max_uses=cls._discussion_web_search_max_uses,
            preset_persona_id=preset_persona_id,
            persona_locked=bool(preset_persona_id),
        )
        cls._append_discussion_turn(
            db=db,
            discussion_id=discussion_id,
            user_message=user_message,
            assistant_message=answer.get("answer", ""),
            provider=answer.get("provider", "fallback"),
            model=answer.get("model", "rule-based"),
            persona_id=answer.get("persona_id"),
            persona_name=answer.get("persona_name"),
        )

        answer["discussion_id"] = discussion_id
        answer["context_sources"] = list(session.get("context_sources") or [])
        answer["context_chunk_count"] = len(augmented_context_chunks)
        answer["used_cached_context"] = True
        return answer

    @classmethod
    def collect_discussion_context(
        cls,
        book: Book,
        include_web_context: bool = True,
        max_chunks: int = 4,
    ) -> Tuple[List[str], List[str]]:
        chunks: List[str] = []
        sources: List[str] = []

        if book.description:
            base = re.sub(r"\s+", " ", book.description).strip()
            if base:
                chunks.extend(cls._split_to_chunks(base, chunk_len=230, max_chunks=max_chunks))
                sources.append("db:books.description")

        if include_web_context and len(chunks) < max_chunks:
            links = [
                book.aladin_link,
                book.yes24_link,
                book.kyobo_link,
                book.coupang_link,
            ]
            for url in links:
                if len(chunks) >= max_chunks:
                    break
                if not url or not cls._is_valid_web_url(url):
                    continue
                text = cls._fetch_page_text(url)
                if not text:
                    continue
                remaining = max_chunks - len(chunks)
                page_chunks = cls._split_to_chunks(text, chunk_len=230, max_chunks=remaining)
                if not page_chunks:
                    continue
                chunks.extend(page_chunks)
                hostname = urlparse(url).netloc or "external"
                sources.append(f"web:{hostname}")

        if not chunks:
            chunks.append(
                f"{book.title} / 저자 {book.author or '미상'} / 테마 {(book.theme or '미지정')} / "
                "상세 소개가 부족해 일반 문맥 기반으로 토론합니다."
            )
            sources.append("db:fallback")

        return chunks[:max_chunks], sources[: max_chunks + 1]

    @staticmethod
    def _is_valid_web_url(url: str) -> bool:
        parsed = urlparse(url.strip())
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)

    @staticmethod
    def _fetch_page_text(url: str, timeout_seconds: float = 4.0) -> str:
        try:
            safe_url = validate_outbound_url(url)
            response = requests.get(
                safe_url,
                timeout=timeout_seconds,
                allow_redirects=False,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/122.0.0.0 Safari/537.36"
                    )
                },
            )
            if response.status_code >= 400:
                return ""
            html = response.text or ""
            html = re.sub(r"(?is)<script[^>]*>.*?</script>", " ", html)
            html = re.sub(r"(?is)<style[^>]*>.*?</style>", " ", html)
            text = re.sub(r"(?is)<[^>]+>", " ", html)
            text = re.sub(r"&nbsp;|&#160;", " ", text)
            text = re.sub(r"\s+", " ", text).strip()
            return text[:2400]
        except SSRFProtectionError:
            return ""
        except Exception:
            return ""

    @staticmethod
    def _split_to_chunks(text: str, chunk_len: int = 230, max_chunks: int = 4) -> List[str]:
        if not text:
            return []
        sentences = re.split(r"(?<=[\.\!\?。！？])\s+", text)
        chunks: List[str] = []
        for sentence in sentences:
            normalized = re.sub(r"\s+", " ", sentence).strip()
            if len(normalized) < 35:
                continue
            if len(normalized) > chunk_len:
                normalized = normalized[:chunk_len] + "..."
            chunks.append(normalized)
            if len(chunks) >= max_chunks:
                break
        if not chunks and text:
            chunks = [text[:chunk_len] + ("..." if len(text) > chunk_len else "")]
        return chunks

    @staticmethod
    def _extract_query_tokens(text: str) -> List[str]:
        tokens = re.findall(r"[0-9a-zA-Z가-힣]{2,}", (text or "").lower())
        stopwords = {
            "도서",
            "책",
            "내용",
            "대한",
            "관련",
            "이것",
            "저것",
            "그리고",
            "토론",
            "질문",
            "사용자",
            "현재",
            "이전",
            "the",
            "and",
            "for",
            "with",
        }
        return [token for token in tokens if token not in stopwords]

    @classmethod
    def _rank_chunks_by_relevance(
        cls,
        context_chunks: List[str],
        query: str,
        top_k: int,
    ) -> List[str]:
        if not context_chunks:
            return []
        query_tokens = cls._extract_query_tokens(query)
        if not query_tokens:
            return context_chunks[:top_k]

        scored: List[Tuple[int, str]] = []
        for chunk in context_chunks:
            lowered = chunk.lower()
            score = 0
            for token in query_tokens:
                if token in lowered:
                    score += 1
            scored.append((score, chunk))
        scored.sort(key=lambda row: row[0], reverse=True)

        ranked = [chunk for _, chunk in scored if chunk]
        return ranked[:top_k]

    @classmethod
    def _append_discussion_turn(
        cls,
        db: Session,
        discussion_id: str,
        user_message: str,
        assistant_message: str,
        provider: str = "fallback",
        model: str = "rule-based",
        persona_id: Optional[str] = None,
        persona_name: Optional[str] = None,
    ) -> None:
        session = cls._discussion_sessions.get(discussion_id)
        if not session:
            return
        history = session.setdefault("history", [])
        history.append(
            {
                "user": user_message[:1200],
                "assistant": assistant_message[:1600],
                "provider": provider,
                "model": model,
                "persona_id": persona_id or "",
                "persona_name": persona_name or "",
                "created_at": datetime.utcnow().isoformat(),
            }
        )
        session["history"] = history[-10:]
        session["updated_at"] = time.time()

        session_row = (
            db.query(AIDiscussionSession)
            .filter(AIDiscussionSession.discussion_id == discussion_id)
            .first()
        )
        if not session_row:
            return

        session_row.conversation_history = json.dumps(session["history"], ensure_ascii=False)
        session_row.context_sources = json.dumps(session.get("context_sources") or [], ensure_ascii=False)
        session_row.turn_count = int(session_row.turn_count or 0) + 1
        session_row.updated_at = datetime.utcnow()
        db.commit()

    @classmethod
    def _cleanup_discussion_sessions(cls) -> None:
        now_ts = time.time()
        expired_ids = [
            discussion_id
            for discussion_id, session in cls._discussion_sessions.items()
            if (now_ts - float(session.get("updated_at", 0.0))) > cls._discussion_session_ttl_seconds
        ]
        for discussion_id in expired_ids:
            cls._discussion_sessions.pop(discussion_id, None)

    @classmethod
    def _restore_discussion_session_from_db(
        cls,
        db: Session,
        discussion_id: str,
        user_id: int,
    ) -> Optional[dict]:
        session_row = (
            db.query(AIDiscussionSession)
            .filter(
                AIDiscussionSession.discussion_id == discussion_id,
                AIDiscussionSession.user_id == user_id,
            )
            .first()
        )
        if not session_row:
            return None

        def load_list(raw: Optional[str]) -> List:
            if not raw:
                return []
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                return []
            return parsed if isinstance(parsed, list) else []

        restored = {
            "user_id": int(session_row.user_id),
            "book_id": int(session_row.book_id),
            "topic": session_row.topic or "",
            "context_chunks": [str(item) for item in load_list(session_row.context_chunks)],
            "context_sources": [str(item) for item in load_list(session_row.context_sources)],
            "history": load_list(session_row.conversation_history),
            "created_at": (session_row.created_at.timestamp() if session_row.created_at else time.time()),
            "updated_at": (session_row.updated_at.timestamp() if session_row.updated_at else time.time()),
        }

        cls._discussion_sessions[discussion_id] = restored
        return restored

    @classmethod
    def generate_curator_comments(cls, books_data: List[dict]) -> List[dict]:
        service = cls._get_service()
        if service is None:
            return []

        used_names: List[str] = []
        results: List[dict] = []
        for book_data in books_data:
            theme = (book_data.get("theme") or "growth").strip().lower()
            available = [curator for curator in cls.CURATORS if theme in curator["themes"]] or cls.CURATORS
            recent_block = set(used_names[-2:])
            pick_candidates = [curator for curator in available if curator["name"] not in recent_block] or available
            curator = random.choice(pick_candidates)
            used_names.append(curator["name"])

            candidate = BookCandidate(
                id=int(book_data.get("id") or 0),
                title=str(book_data.get("title") or ""),
                author=str(book_data.get("author") or ""),
                theme=theme,
                category=str(book_data.get("category") or ""),
                summary=str(book_data.get("description") or "")[:240],
            )
            request = CuratorCommentRequest(
                book=candidate,
                curator_name=curator["name"],
                curator_specialty=curator["specialty"],
            )
            comment_result = service.curator_comment(request)

            results.append(
                {
                    "book_id": book_data.get("id"),
                    "curator_name": curator["name"],
                    "curator_specialty": curator["specialty"],
                    "curator_avatar": curator["avatar"],
                    "comment": comment_result.comment,
                }
            )

        return results
