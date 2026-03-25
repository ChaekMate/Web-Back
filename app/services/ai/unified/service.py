from __future__ import annotations

import re
from typing import Dict, List

from .gateway import (
    ClaudeGateway,
    GeminiGateway,
    OpenAIGateway,
    get_task_model_name,
    get_task_provider_map,
)
from .models import (
    CompareBookInsight,
    CompareRequest,
    CompareResult,
    CuratorCommentRequest,
    CuratorCommentResult,
    DiscussRequest,
    DiscussResult,
    RecommendRequest,
    RecommendResult,
)
from .prompts import (
    build_chat_prompt,
    build_compare_prompt,
    build_curator_prompt,
    build_discuss_prompt,
    build_recommend_prompt,
)


class UnifiedAIService:
    """추천/비교/토론/큐레이터를 통합 제공하는 AI 서비스."""

    RECOMMEND_TEXT_KO_MAP = {
        "self-improvement": "자기계발",
        "humanities": "인문",
        "economics": "경제/경영",
        "novel": "소설",
        "essay": "에세이",
        "children": "아동",
        "youth": "청소년",
        "science": "과학",
        "history": "역사",
        "philosophy": "철학",
        "psychology": "심리",
        "business": "비즈니스",
        "technology": "기술",
        "religion": "종교",
        "politics": "정치",
        "society": "사회",
        "art": "예술",
        "travel": "여행",
        "cooking": "요리",
        "comic": "만화",
        "work": "업무/자기계발",
        "healing": "힐링/정서",
        "growth": "성장/학습",
        "goals": "목표/습관",
    }

    def __init__(
        self,
        gateway: GeminiGateway | None = None,
        task_provider_map: Dict[str, str] | None = None,
    ) -> None:
        # 하위 호환: gateway가 직접 주어지면 모든 기능에서 동일 gateway 사용
        self.single_gateway = gateway
        self.task_provider_map = task_provider_map or get_task_provider_map()
        self.gateways = {
            "gemini": GeminiGateway(),
            "claude": ClaudeGateway(),
            "openai": OpenAIGateway(),
        }

        self.last_call_meta: Dict[str, Dict[str, str]] = {}

    def recommend(self, request: RecommendRequest) -> RecommendResult:
        prompt = build_recommend_prompt(request)
        payload = self._generate_json(
            task="recommend",
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            json_rule=prompt.json_rule,
            temperature=0.25,
            max_output_tokens=420,
        )
        if payload is None:
            # 2차 시도: 더 짧은 JSON 스키마로 재요청해 파싱 실패 빈도 감소
            compact_json_rule = '반드시 JSON만 출력: {"analysis":"...","recommended_ids":[1,2,3]}'
            compact_user_prompt = (
                f"[요청]\n{request.user_message}\n\n"
                f"[성향]\n{request.profile_summary or '-'}\n\n"
                f"[후보]\n"
                + "\n".join(
                    [
                        f"- id={book.id}, 제목={book.title}, 테마={self._localize_recommend_text(book.theme or '-')}"
                        for book in request.candidates
                    ]
                )
                + f"\n\n[규칙]\n- {request.top_k}권만 추천\n- id는 후보 목록에 있는 값만 사용"
            )
            payload = self._generate_json(
                task="recommend",
                system_prompt=prompt.system_prompt,
                user_prompt=compact_user_prompt,
                json_rule=compact_json_rule,
                temperature=0.2,
                max_output_tokens=320,
            )
        if payload is None:
            return self._fallback_recommend(request)

        recommended_ids = self._normalize_int_list(payload.get("recommended_ids"))
        if not recommended_ids:
            recommended_ids = [book.id for book in request.candidates[: request.top_k]]

        reasons_raw = payload.get("reasons") or []
        reasons: Dict[int, str] = {}
        if isinstance(reasons_raw, list):
            for item in reasons_raw:
                if not isinstance(item, dict):
                    continue
                book_id = item.get("book_id")
                reason = str(item.get("reason", "")).strip()
                if isinstance(book_id, int) and reason:
                    reasons[book_id] = self._localize_recommend_text(reason)

        for book_id in recommended_ids:
            reasons.setdefault(book_id, "독서 성향 및 입력 의도와의 연관성이 높습니다.")

        analysis = str(payload.get("analysis", "")).strip() or "사용자 요청과 성향을 바탕으로 추천했습니다."
        analysis = self._localize_recommend_text(analysis)
        return RecommendResult(analysis=analysis, recommended_ids=recommended_ids, reasons=reasons)

    def compare(self, request: CompareRequest) -> CompareResult:
        prompt = build_compare_prompt(request)
        payload = self._generate_json(
            task="compare",
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            json_rule=prompt.json_rule,
        )
        if payload is None:
            return self._fallback_compare(request)

        winner_book_id = payload.get("winner_book_id")
        if not isinstance(winner_book_id, int):
            winner_book_id = request.books[0].id

        insights: List[CompareBookInsight] = []
        raw_insights = payload.get("book_insights")
        if isinstance(raw_insights, list):
            for item in raw_insights:
                if not isinstance(item, dict):
                    continue
                book_id = item.get("book_id")
                if not isinstance(book_id, int):
                    continue
                fit_score = float(item.get("fit_score", 0.0))
                pros = [str(v) for v in (item.get("pros") or []) if str(v).strip()]
                cons = [str(v) for v in (item.get("cons") or []) if str(v).strip()]
                insights.append(
                    CompareBookInsight(
                        book_id=book_id,
                        fit_score=max(0.0, min(100.0, fit_score)),
                        pros=pros[:3] or ["성향 일치 요소가 존재합니다."],
                        cons=cons[:3] or ["일부 성향과의 차이가 있습니다."],
                    )
                )

        if not insights:
            return self._fallback_compare(request)

        summary = str(payload.get("summary", "")).strip() or "종합 적합도 기준으로 우선순위를 제안합니다."
        return CompareResult(winner_book_id=winner_book_id, summary=summary, insights=insights)

    def discuss(self, request: DiscussRequest) -> DiscussResult:
        current_question = (request.current_question or self._extract_current_question(request.user_message)).strip()
        request.current_question = current_question
        prompt = build_discuss_prompt(request)
        text_answer = self._generate_text(
            task="discuss",
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            temperature=0.4,
            max_output_tokens=520,
            use_web_search=request.use_web_search,
            web_search_max_uses=request.web_search_max_uses,
        )
        if text_answer is not None:
            answer = self._normalize_discussion_answer(text_answer, request.topic, current_question)
            previous_answer = self._extract_last_assistant_reply(request.recent_dialogue)
            needs_rewrite = self._is_case_missing_in_answer(current_question, answer)
            if previous_answer and self._is_discussion_answer_repetitive(answer, previous_answer):
                needs_rewrite = True
            if needs_rewrite:
                rewritten = self._rewrite_repetitive_discussion_answer(
                    topic=request.topic,
                    question=current_question,
                    draft_answer=answer,
                    previous_answer=previous_answer,
                    context_chunks=request.context_chunks[:2],
                    use_web_search=request.use_web_search,
                    web_search_max_uses=request.web_search_max_uses,
                )
                if rewritten:
                    answer = rewritten
            if self._is_case_missing_in_answer(current_question, answer):
                answer = self._build_case_targeted_answer(current_question)
            if answer:
                meta = self.get_last_call_meta("discuss")
                gateway = self.gateways.get(meta.get("provider", ""))
                references = list(getattr(gateway, "last_web_search_references", []) or []) if gateway else []
                return DiscussResult(
                    stance=self._infer_stance(current_question),
                    answer=answer,
                    references=references[:5],
                )

        payload = self._generate_json(
            task="discuss",
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            json_rule=prompt.json_rule,
            use_web_search=request.use_web_search,
            web_search_max_uses=request.web_search_max_uses,
        )
        if payload is None:
            compact_json_rule = '반드시 JSON만 출력: {"stance":"중립","answer":"...","references":["..."]}'
            compact_user_prompt = (
                f"[토론 주제]\n{request.topic}\n\n"
                f"[현재 질문]\n{current_question}\n\n"
                f"[근거]\n" + "\n".join([f"- {chunk}" for chunk in request.context_chunks[:5]]) + "\n\n"
                "[규칙]\n"
                "- 현재 질문에 직접 답할 것\n"
                "- 3~5문장\n"
                "- JSON 외 텍스트 금지"
            )
            payload = self._generate_json(
                task="discuss",
                system_prompt=prompt.system_prompt,
                user_prompt=compact_user_prompt,
                json_rule=compact_json_rule,
                temperature=0.2,
                max_output_tokens=480,
                use_web_search=request.use_web_search,
                web_search_max_uses=request.web_search_max_uses,
            )
            if payload is None:
                return self._fallback_discuss(request, current_question=current_question)

        stance = str(payload.get("stance", "중립")).strip() or "중립"
        raw_answer = str(payload.get("answer", "")).strip()
        answer = self._normalize_discussion_answer(raw_answer, request.topic, current_question)
        previous_answer = self._extract_last_assistant_reply(request.recent_dialogue)
        needs_rewrite = self._is_case_missing_in_answer(current_question, answer)
        if previous_answer and self._is_discussion_answer_repetitive(answer, previous_answer):
            needs_rewrite = True
        if needs_rewrite:
            rewritten = self._rewrite_repetitive_discussion_answer(
                topic=request.topic,
                question=current_question,
                draft_answer=answer,
                previous_answer=previous_answer,
                context_chunks=request.context_chunks[:2],
                use_web_search=request.use_web_search,
                web_search_max_uses=request.web_search_max_uses,
            )
            if rewritten:
                answer = rewritten
        if self._is_case_missing_in_answer(current_question, answer):
            answer = self._build_case_targeted_answer(current_question)
        if not answer:
            return self._fallback_discuss(request, current_question=current_question)
        references_raw = payload.get("references")
        if isinstance(references_raw, list):
            references = [str(v).strip() for v in references_raw if str(v).strip()]
        elif isinstance(references_raw, str) and references_raw.strip():
            references = [references_raw.strip()]
        else:
            references = []
        return DiscussResult(stance=stance, answer=answer, references=references[:5])

    def curator_comment(self, request: CuratorCommentRequest) -> CuratorCommentResult:
        prompt = build_curator_prompt(request)
        payload = self._generate_json(
            task="curator",
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            json_rule=prompt.json_rule,
            temperature=0.7,
            max_output_tokens=220,
        )
        if payload is None:
            return CuratorCommentResult(
                comment="핵심 메시지가 분명한 책으로 현재 관심사와 연결하기 좋습니다. 읽고 나면 바로 적용할 관점을 얻을 수 있습니다."
            )
        comment = str(payload.get("comment", "")).strip()
        if not comment:
            comment = "핵심 메시지가 분명한 책으로 현재 관심사와 연결하기 좋습니다. 읽고 나면 바로 적용할 관점을 얻을 수 있습니다."
        return CuratorCommentResult(comment=comment)

    def chat_reply(
        self,
        user_message: str,
        profile_summary: str = "",
        recent_dialogue: str = "",
        context_note: str = "",
    ) -> str:
        prompt = build_chat_prompt(
            user_message=user_message,
            profile_summary=profile_summary,
            recent_dialogue=recent_dialogue,
            context_note=context_note,
        )
        payload = self._generate_json(
            task="chat",
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            json_rule=prompt.json_rule,
            temperature=0.45,
            max_output_tokens=380,
        )
        if payload is None:
            return (
                "그렇게 느낄 수 있어요. 지금 마음과 상황을 기준으로 차근차근 정리해볼게요. "
                "원하면 다음 답변에서 분위기나 관심 주제를 더 구체적으로 맞춰서 안내해드릴게요."
            )

        reply = str(payload.get("reply", "")).strip()
        if not reply:
            return (
                "말씀해주신 상황이 충분히 이해돼요. 지금 느끼는 감정을 무시하지 말고, "
                "원하시면 제가 다음 질문으로 부담 없이 대화를 이어갈게요."
            )
        return reply

    def _fallback_recommend(self, request: RecommendRequest) -> RecommendResult:
        top_books = request.candidates[: max(1, request.top_k)]
        recommended_ids = [book.id for book in top_books]
        reasons = {
            book.id: "요청 주제 및 기본 선호 축과의 정합성이 높아 우선 추천합니다."
            for book in top_books
        }
        return RecommendResult(
            analysis="AI 응답을 받지 못해 후보 우선순위 기반 기본 추천을 제공합니다.",
            recommended_ids=recommended_ids,
            reasons=reasons,
        )

    def _fallback_compare(self, request: CompareRequest) -> CompareResult:
        base = request.books[0]
        insights: List[CompareBookInsight] = []
        score = 74.0
        for idx, book in enumerate(request.books):
            insights.append(
                CompareBookInsight(
                    book_id=book.id,
                    fit_score=max(0.0, min(100.0, score - idx * 4.5)),
                    pros=["핵심 주제가 명확합니다.", "독서 성향과 접점이 있습니다."],
                    cons=["개인 선호 세부축과 일부 차이가 있습니다."],
                )
            )
        return CompareResult(
            winner_book_id=base.id,
            summary="AI 비교 응답 실패로 기본 점수 규칙에 따라 우선순위를 제안했습니다.",
            insights=insights,
        )

    @staticmethod
    def _extract_current_question(user_message: str) -> str:
        if not user_message:
            return ""
        marker = "[현재 사용자 메시지]"
        idx = user_message.rfind(marker)
        if idx >= 0:
            extracted = user_message[idx + len(marker):].strip()
            if extracted:
                return extracted
        return user_message.strip()

    def _fallback_discuss(
        self,
        request: DiscussRequest,
        current_question: str | None = None,
        question_case: str | None = None,
    ) -> DiscussResult:
        active_question = self._extract_current_question(current_question or request.user_message)
        relevant_chunks = self._select_relevant_chunks(active_question, request.context_chunks, top_k=3)
        short_refs = [self._trim_chunk(chunk, 130) for chunk in relevant_chunks[:3]]
        stance = self._infer_stance(active_question)
        answer = (
            "지금은 답을 안정적으로 정리하지 못했어요. 같은 질문을 한 번만 더 보내주시면, "
            "이 책의 핵심 맥락을 중심으로 바로 이어서 답해볼게요."
        )
        return DiscussResult(stance=stance, answer=answer, references=short_refs)

    @staticmethod
    def _split_to_sentences(text: str) -> List[str]:
        if not text:
            return []
        fragments = re.split(r"(?<=[.!?。])\s+|\n+", text.strip())
        result: List[str] = []
        for fragment in fragments:
            sentence = fragment.strip(" \"'“”‘’*-")
            if not sentence:
                continue
            result.append(sentence)
        return result

    @classmethod
    def _classify_discussion_case(cls, question: str) -> str:
        compact = re.sub(r"\s+", "", (question or "").lower())
        if any(token in compact for token in ["저자가", "가장중요", "중요하게말", "핵심메시지", "전하려는", "말하고싶은"]):
            return "author_intent"
        if any(token in compact for token in ["초보", "입문", "어려", "힘들", "난이도", "배경지식"]):
            return "readability"
        if any(token in compact for token in ["보수", "거북", "안맞", "성향", "맞을까", "거리감", "불편"]):
            return "fit_concern"
        if any(token in compact for token in ["처음읽", "쉽게설명", "쉽게말", "처음보는사람"]):
            return "summary"
        if any(token in compact for token in ["생각해볼", "더생각", "곱씹", "돌아보", "내삶"]):
            return "interpretation"
        if any(token in compact for token in ["눈여겨", "주목", "포인트", "부분", "장면"]):
            return "key_points"
        if any(
            token in compact
            for token in [
                "라고생각",
                "내생각",
                "같아",
                "같아요",
                "거든",
                "라고봐",
                "라고느껴",
                "동의",
                "반대",
                "오히려",
                "별로",
                "실망",
                "아쉬워",
                "지루",
                "재미없",
                "좋았어",
                "좋았어요",
                "좋더라",
                "싫어",
                "별로였",
            ]
        ):
            return "opinion_statement"
        if any(token in compact for token in ["왜", "의미", "뜻", "해석", "어떻게봐"]):
            return "interpretation"
        if any(token in compact for token in ["실천", "적용", "방법", "행동", "습관"]):
            return "practical_application"
        if any(token in compact for token in ["한계", "비판", "문제", "아쉬운"]):
            return "criticism"
        if any(token in compact for token in ["좋아", "선호", "취향", "어느쪽", "더나아"]):
            return "preference"
        return "general"

    @staticmethod
    def _strip_discussion_meta_leakage(text: str) -> str:
        cleaned = (text or "").strip()
        cleaned = re.sub(r"\[(사전 도서 분석 노트|근거 컨텍스트|페르소나 라우팅|내부 응답 가이드)\]\s*", "", cleaned)
        cleaned = re.sub(
            r"(도서 정보|토론 주제|핵심 맥락|답변 방향|참고 근거|사전 분석 요약|웹 근거 활용 여부)\s*:\s*",
            "",
            cleaned,
        )
        cleaned = re.sub(r"질문하신 [^\n]*?관점에서 보면,\s*", "", cleaned)
        cleaned = re.sub(r"근거 문맥에서는\s*", "", cleaned)
        cleaned = re.sub(r"라는 흐름이 보입니다\.?", " ", cleaned)
        cleaned = re.sub(r"원하시면 다음 답변에서[^\n]*", " ", cleaned)
        cleaned = re.sub(r"[^\.!?。\n]*를 바탕으로 진행하는 토론입니다[\.!?。]?", " ", cleaned)
        cleaned = re.sub(r"이번 대화에서는[^\n]*", " ", cleaned)
        cleaned = re.sub(r"참고 배경은[^\n]*", " ", cleaned)
        cleaned = re.sub(r"답변은[^\n]*방향으로 정리합니다[\.!?。]?", " ", cleaned)
        cleaned = re.sub(r"질문 의도에 직접 답하고[^\n]*", " ", cleaned)
        cleaned = re.sub(r"중립적이고 자연스러운 말투[^\n]*", " ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" -\n\t")
        return cleaned

    @staticmethod
    def _remove_repeated_discussion_tail(text: str) -> str:
        cleaned = (text or "").strip()
        cleaned = re.sub(r"(이 책|해당 도서) 독서 토론", r"\1", cleaned)
        cleaned = re.sub(r"(이 책|해당 도서)\s*/\s*[^ ]+", r"\1", cleaned)
        cleaned = re.sub(r"(이 책|해당 도서)\s*\([^)]+\)\s*", r"\1 ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned

    @staticmethod
    def _remove_first_person_phrases(text: str) -> str:
        cleaned = (text or "").strip()
        replacements = [
            (r"\b제 생각에는\b", "이 질문에서는"),
            (r"\b제가 보기에는\b", "보면"),
            (r"\b제가 느끼기에는\b", "보면"),
            (r"\b제가 볼 때\b", "보면"),
            (r"\b저로서는\b", "이 경우에는"),
            (r"\b저는\b", ""),
            (r"\b제가\b", ""),
            (r"\b저도\b", ""),
            (r"\b제 기준에서는\b", "이 기준에서는"),
        ]
        for pattern, repl in replacements:
            cleaned = re.sub(pattern, repl, cleaned)
        cleaned = re.sub(r"(^|[.!?。]\s*)(저는|제가|저도)\s*", r"\1", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned

    @classmethod
    def _normalize_discussion_answer(cls, text: str, topic: str, question: str) -> str:
        cleaned = cls._remove_repeated_discussion_tail(cls._strip_discussion_meta_leakage(text))
        cleaned = cls._remove_first_person_phrases(cleaned)
        topic_base = re.sub(r"\s*독서 토론$", "", (topic or "")).strip()
        if topic_base:
            cleaned = cleaned.replace(f"『{topic_base}』", "이 책")
            cleaned = cleaned.replace(topic_base, "이 책")
        cleaned = re.sub(r"『[^』]+』", "이 책", cleaned)
        cleaned = re.sub(r"(이 책|해당 도서)\s*[\"'“”‘’][^\"'“”‘’]+[\"'“”‘’]", r"\1", cleaned)
        cleaned = re.sub(
            r"^(알겠습니다\.?|확인했습니다\.?|네,\s*이해했습니다\.?|네,\s*이해합니다\.?|좋은 질문이에요\.?|이해합니다\.?|말씀해 주셔서 감사합니다\.?|감사합니다\.?)\s*",
            "",
            cleaned,
        )
        cleaned = re.sub(r"^네,\s*", "", cleaned)
        cleaned = re.sub(r"^이 책이 별로였다는 점에 대해 말씀해 주셔서 감사합니다\.?\s*", "", cleaned)
        cleaned = re.sub(r"저도 처음에는[^.?!。]*[.?!。]\s*", "", cleaned)
        cleaned = re.sub(r"\b첫째,\s*", "", cleaned)
        cleaned = re.sub(r"\b둘째,\s*", "", cleaned)
        cleaned = re.sub(r"\b셋째,\s*", "", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        sentences = cls._split_to_sentences(cleaned)
        if not sentences:
            return ""
        question_case = cls._classify_discussion_case(question)
        if len(sentences) < 4:
            sentences.extend(cls._build_discussion_padding_lines(question_case))
        return " ".join(sentences[:5]).strip()

    @staticmethod
    def _extract_last_assistant_reply(recent_dialogue: str) -> str:
        if not recent_dialogue:
            return ""
        matches = re.findall(r"AI:\s*(.+?)(?=(?:\n사용자:|\Z))", recent_dialogue, flags=re.S)
        if not matches:
            return ""
        return matches[-1].strip()

    @staticmethod
    def _normalize_similarity_text(text: str) -> set[str]:
        tokens = re.findall(r"[0-9A-Za-z가-힣]{2,}", (text or "").lower())
        stop = {"이책", "해당", "도서", "저자", "주식", "투자", "설명", "내용", "핵심", "사용자"}
        return {token for token in tokens if token not in stop}

    @staticmethod
    def _normalize_focus_token(token: str) -> str:
        value = (token or "").strip().lower()
        synonym_groups = {
            "beginner": ["초보", "입문", "처음", "기초"],
            "difficulty": ["어렵", "힘들", "난이도", "쉽", "버겁", "배경지식"],
            "fit": ["보수", "거북", "거리감", "불편", "안맞", "성향"],
            "core": ["핵심", "중요", "메시지", "본질", "관점"],
            "reflection": ["생각", "의미", "해석", "질문", "돌아보"],
            "practical": ["실천", "적용", "방법", "행동", "시작"],
            "critic": ["비판", "문제", "한계", "아쉬", "단정"],
            "author": ["저자", "작가"],
        }
        for normalized, items in synonym_groups.items():
            if any(item in value for item in items):
                return normalized
        return value

    @classmethod
    def _extract_question_focus_terms(cls, text: str) -> List[str]:
        raw_tokens = re.findall(r"[0-9A-Za-z가-힣]{2,}", (text or "").lower())
        stopwords = {
            "이책", "해당", "도서", "저자", "내용", "뭐야", "뭔지", "정도", "관점", "느낌",
            "읽기", "읽는", "읽고", "있어", "같아", "거든", "나는", "내가", "정말", "그냥",
        }
        focus_terms: List[str] = []
        seen = set()
        for token in raw_tokens:
            normalized = cls._normalize_focus_token(token)
            if normalized in stopwords or len(normalized) < 2 or normalized in seen:
                continue
            seen.add(normalized)
            focus_terms.append(normalized)
        return focus_terms[:4]

    @classmethod
    def _render_focus_labels(cls, focus_terms: List[str]) -> str:
        labels = {
            "beginner": "초보자 관점",
            "difficulty": "난이도",
            "fit": "독자 성향과의 거리감",
            "core": "핵심 메시지",
            "reflection": "더 생각해볼 지점",
            "practical": "실제 적용 방법",
            "critic": "비판적으로 볼 지점",
            "author": "저자의 의도",
        }
        rendered = [labels.get(term, term) for term in focus_terms]
        return ", ".join(rendered) if rendered else "현재 질문의 핵심 포인트"

    @classmethod
    def _is_discussion_answer_repetitive(cls, answer: str, previous_answer: str) -> bool:
        current = cls._normalize_similarity_text(answer)
        previous = cls._normalize_similarity_text(previous_answer)
        if not current or not previous:
            return False
        overlap = len(current & previous)
        base = max(1, min(len(current), len(previous)))
        return (overlap / base) >= 0.68

    @classmethod
    def _is_case_missing_in_answer(cls, question: str, answer: str) -> bool:
        question_case = cls._classify_discussion_case(question)
        normalized = (answer or "").lower()
        if question_case == "readability":
            return not any(token in normalized for token in ["초보", "입문", "난이도", "어렵", "배경지식", "쉽"])
        if question_case == "fit_concern":
            return not any(token in normalized for token in ["보수", "거북", "거리감", "불편", "성향", "안 맞"])
        return False

    def _rewrite_repetitive_discussion_answer(
        self,
        topic: str,
        question: str,
        draft_answer: str,
        previous_answer: str,
        context_chunks: List[str],
        use_web_search: bool,
        web_search_max_uses: int,
    ) -> str:
        context_text = "\n".join([f"- {chunk}" for chunk in context_chunks if chunk]) or "- 없음"
        focus_terms = self._extract_question_focus_terms(question)
        focus_labels = self._render_focus_labels(focus_terms)
        rewrite_prompt = (
            f"[도서]\n{topic}\n\n"
            f"[현재 질문]\n{question}\n\n"
            f"[질문 초점]\n{focus_labels}\n\n"
            f"[직전 답변]\n{previous_answer}\n\n"
            f"[현재 초안]\n{draft_answer}\n\n"
            f"[참고 맥락]\n{context_text}\n\n"
            "[요구사항]\n"
            "- 현재 질문에만 직접 답할 것\n"
            "- 직전 답변과 같은 설명을 반복하지 말 것\n"
            "- 질문 초점에 해당하는 포인트를 분명하게 포함할 것\n"
            "- 4~5문장, 자연스러운 한국어 문단형\n"
            "- 책 제목 반복 최소화, 필요하면 '이 책'으로 표현\n"
            "- 확인 멘트나 감사 멘트 없이 바로 본론으로 답할 것\n"
        )
        rewritten = self._generate_text(
            task="discuss",
            system_prompt=(
                "당신은 책 토론 답변을 다듬는 어시스턴트입니다. "
                "현재 질문에 맞게 답을 다시 쓰고, 직전 답변과의 중복을 줄이세요."
            ),
            user_prompt=rewrite_prompt,
            temperature=0.35,
            max_output_tokens=420,
            use_web_search=use_web_search,
            web_search_max_uses=web_search_max_uses,
        )
        if not rewritten:
            return ""
        return self._normalize_discussion_answer(rewritten, topic, question)

    @classmethod
    def _build_discussion_padding_lines(cls, question_case: str) -> List[str]:
        if question_case == "readability":
            return [
                "다만 아주 쉬운 입문서처럼 읽히는 책은 아니라서, 기본적인 투자 흐름이나 용어에 익숙하면 훨씬 편하게 읽힙니다.",
                "처음 읽는다면 모든 주장에 바로 동의하려 하기보다, 어떤 관점으로 시장을 해석하는 책인지부터 잡는 편이 좋습니다.",
                "그래서 초보 독자에게는 투자 철학을 넓히는 책으로는 유효하지만, 첫 입문서로는 다소 부담스러울 수 있습니다.",
            ]
        if question_case == "fit_concern":
            return [
                "특히 투자 관점이 보수적이라면 책이 제시하는 문제의식이나 어조에서 거리감을 느낄 수 있습니다.",
                "다만 모든 주장에 동의하지 않더라도, 왜 이런 관점이 나오는지 참고하는 용도로 읽으면 얻는 부분은 있습니다.",
                "그래서 이 책은 투자 원칙을 바꾸기보다, 내 입장과 어디서 충돌하는지 점검하는 읽기 방식이 더 잘 맞습니다.",
            ]
        if question_case == "opinion_statement":
            return [
                "그렇게 느껴지는 이유를 짚어보면, 이 책이 개인 차이보다 하나의 방향을 강하게 제시하는 편이기 때문입니다.",
                "그래서 이 책은 그대로 받아들이기보다, 어떤 부분은 공감되고 어떤 부분은 과하다고 느껴지는지 나눠서 읽는 편이 더 자연스럽습니다.",
                "결국 이 책이 주는 메시지를 전부 수용하느냐보다, 내 삶에 맞는 부분만 골라 가져가는 태도가 더 중요합니다.",
            ]
        if question_case == "author_intent":
            return [
                "핵심은 정보를 많이 주는 데보다 독자가 삶의 기준을 다시 점검하게 만드는 데 있습니다.",
                "그래서 읽을 때도 세부 주장 하나하나보다, 저자가 반복해서 붙드는 기준이 무엇인지 보는 게 더 중요합니다.",
                "이 관점으로 읽으면 이 책이 왜 이런 톤을 유지하는지도 더 선명하게 보입니다.",
            ]
        if question_case == "summary":
            return [
                "쉽게 말하면 이 책은 바깥 조건보다 내 안의 균형과 기준을 먼저 돌아보라고 권하는 책입니다.",
                "처음 읽을 때는 세부 실천법보다, 저자가 왜 균형과 성찰을 강조하는지부터 잡으면 이해가 훨씬 쉬워집니다.",
                "그다음에 실제 생활에 연결할 수 있는 부분만 천천히 가져오면 됩니다.",
            ]
        if question_case == "practical_application":
            return [
                "적용은 거창하게 시작하기보다, 지금 내 삶에서 가장 불균형하게 느껴지는 한 지점을 정하는 것부터가 좋습니다.",
                "그다음 그 지점을 바꾸기 위한 작은 습관 하나를 정하면 책의 메시지가 훨씬 현실적으로 다가옵니다.",
                "중요한 건 완벽하게 따라 하는 것보다, 내 생활 안에서 지속 가능한 방식으로 옮기는 것입니다.",
            ]
        return [
            "이 책은 한 번에 결론을 주기보다, 독자가 스스로 삶의 기준을 다시 정리하게 만드는 쪽에 가깝습니다.",
            "그래서 읽으면서 공감되는 부분과 거리감이 드는 부분을 함께 적어보면 더 입체적으로 받아들일 수 있습니다.",
            "결국 중요한 건 책의 주장 자체보다, 그 주장이 내 현실과 어떻게 만나는지 살피는 일입니다.",
        ]

    @classmethod
    def _build_case_targeted_answer(cls, question: str) -> str:
        question_case = cls._classify_discussion_case(question)
        if question_case == "readability":
            return (
                "그럴 가능성은 있어요. 이 책은 개념을 아주 친절하게 차근차근 풀어주는 입문서라기보다, 저자의 문제의식과 관점을 먼저 강하게 제시하는 쪽에 가깝습니다. "
                "그래서 배경지식이 많지 않거나 낯선 주제를 처음 접하는 독자라면 처음에는 다소 어렵거나 부담스럽게 느껴질 수 있습니다. "
                "다만 세부 내용을 전부 이해하려 하기보다, 저자가 어떤 질문을 던지고 무엇을 중요하게 보는지 중심으로 읽으면 훨씬 따라가기 쉬워집니다. "
                "기본 개념을 정리한 다른 입문 자료와 같이 보면 훨씬 덜 버겁게 받아들일 수 있습니다."
            )
        if question_case == "fit_concern":
            return (
                "그럴 수 있어요. 독자의 성향이나 관심사에 따라 이 책의 어조와 문제의식이 다소 과감하거나 낯설게 느껴질 수 있습니다. "
                "특히 이미 익숙한 기준이 분명한 상태라면, 이 책이 던지는 주장이나 시선이 불편하게 닿을 수도 있습니다. "
                "다만 모든 주장에 바로 동의하려고 읽기보다, 왜 저자가 이런 관점을 밀어붙이는지 점검해본다고 생각하면 훨씬 덜 거북합니다. "
                "내 입장을 바꾸기 위한 책이라기보다, 다른 시각을 비교해보는 참고서처럼 읽는 편이 더 자연스럽습니다."
            )
        return ""

    @staticmethod
    def _has_direct_preference_resolution(answer: str) -> bool:
        low = (answer or "").lower()
        return any(token in low for token in ["좋", "맞", "선호", "취향", "우선", "더", "덜", "가깝"])

    @classmethod
    def _is_case_aligned_answer(cls, answer: str, question_case: str) -> bool:
        normalized = cls._strip_discussion_meta_leakage(answer)
        low = normalized.lower()
        if question_case == "author_intent":
            return any(token in normalized for token in ["저자", "핵심", "중요", "전하려", "말하"]) and "토론 주제" not in normalized
        if question_case == "summary":
            return any(token in normalized for token in ["쉽게", "처음", "핵심", "요약", "정리"])
        if question_case == "key_points":
            return any(token in normalized for token in ["눈여겨", "주목", "부분", "포인트", "장면"])
        if question_case == "interpretation":
            return any(token in normalized for token in ["생각", "질문", "의미", "해석", "돌아보"])
        if question_case == "opinion_statement":
            return any(token in normalized for token in ["그럴", "그렇게", "현실", "다만", "행복", "성공"])
        if question_case == "practical_application":
            return any(token in normalized for token in ["적용", "실천", "행동", "해보", "시도"])
        if question_case == "criticism":
            return any(token in normalized for token in ["한계", "아쉬", "비판", "문제"])
        if question_case == "preference":
            return cls._has_direct_preference_resolution(normalized)
        return len(cls._split_to_sentences(low)) >= 1 and "원하시면 다음 답변에서" not in normalized

    @classmethod
    def _build_preference_clarification_answer(cls, relevant_chunks: List[str]) -> str:
        evidence = cls._trim_chunk(relevant_chunks[0], 140) if relevant_chunks else "핵심 메시지는 분명하지만 읽는 사람의 현재 관심사에 따라 받아들이는 방식은 달라질 수 있습니다."
        return (
            "이 질문은 정답 하나를 고르기보다, 지금의 관심사와 읽는 목적에 따라 더 잘 맞는 쪽을 정하는 문제가 큽니다.\n"
            f"특히 {evidence}\n"
            "그래서 무엇이 더 맞는지보다, 지금 나에게 더 필요한 관점이 무엇인지부터 정하고 읽는 편이 더 도움이 됩니다."
        )

    @classmethod
    def _build_discussion_filler_lines(cls, question_case: str, relevant_chunks: List[str]) -> List[str]:
        evidence = cls._trim_chunk(relevant_chunks[0], 120) if relevant_chunks else ""
        if question_case == "author_intent":
            return [
                "결국 중요한 건 내용을 외우는 것보다, 저자가 독자에게 어떤 기준을 남기려 하는지 읽어내는 일입니다.",
                f"특히 {evidence}" if evidence else "특히 반복해서 등장하는 주장과 사례를 같이 보면 저자의 핵심 의도가 더 선명해집니다.",
            ]
        if question_case == "opinion_statement":
            return [
                "지금 느끼는 현실 감각을 인정하면서도, 이 책이 성공과 행복을 같은 것으로 보는지 분리해서 읽어보는 게 좋습니다.",
                f"특히 {evidence}" if evidence else "특히 저자가 행복을 성과의 결과보다 태도와 기준의 문제로 보는지 확인해보면 좋습니다.",
            ]
        if question_case == "key_points":
            return [
                "반복되는 표현과 그 표현이 나온 맥락을 같이 보면 핵심이 훨씬 잘 잡힙니다.",
                f"특히 {evidence}" if evidence else "특히 사례가 붙는 대목을 함께 보면 중요한 부분이 더 선명해집니다.",
            ]
        if question_case == "practical_application":
            return [
                "읽은 내용을 바로 적용하려 하기보다, 오늘 바로 해볼 수 있는 작은 행동으로 바꾸는 편이 현실적입니다.",
                f"특히 {evidence}" if evidence else "특히 내 생활에서 바로 시험해볼 수 있는 기준 하나만 먼저 고르는 게 좋습니다.",
            ]
        return [
            "이 책은 결론을 외우기보다, 내 판단 기준과 연결해서 읽을 때 더 또렷해집니다.",
            f"특히 {evidence}" if evidence else "특히 반복해서 강조되는 메시지를 먼저 붙잡고 읽는 게 좋습니다.",
        ]

    @classmethod
    def _enforce_discussion_line_count(
        cls,
        lines: List[str],
        min_lines: int = 2,
        max_lines: int = 4,
    ) -> str:
        normalized: List[str] = []
        seen = set()
        for line in lines:
            candidate = line.strip()
            if not candidate or candidate in seen:
                continue
            normalized.append(candidate)
            seen.add(candidate)
        if len(normalized) < min_lines:
            return "\n".join(normalized)
        return "\n".join(normalized[:max_lines])

    @classmethod
    def _postprocess_discussion_answer(
        cls,
        raw_answer: str,
        question: str,
        question_case: str,
        relevant_chunks: List[str],
        topic: str,
    ) -> str:
        cleaned = cls._strip_discussion_meta_leakage(raw_answer)
        cleaned = cls._remove_repeated_discussion_tail(cleaned)
        if not cleaned:
            return cls._compose_fallback_discuss_answer(
                topic=topic,
                user_message=question,
                relevant_chunks=relevant_chunks,
                question_case=question_case,
            )

        sentences = cls._split_to_sentences(cleaned)
        if not sentences or not cls._is_case_aligned_answer(cleaned, question_case):
            return cls._compose_fallback_discuss_answer(
                topic=topic,
                user_message=question,
                relevant_chunks=relevant_chunks,
                question_case=question_case,
            )

        if question_case == "preference" and not cls._has_direct_preference_resolution(cleaned):
            return cls._build_preference_clarification_answer(relevant_chunks)

        if len(sentences) < 2:
            sentences.extend(cls._build_discussion_filler_lines(question_case, relevant_chunks))

        answer = cls._enforce_discussion_line_count(sentences, min_lines=2, max_lines=4)
        if not answer:
            return cls._compose_fallback_discuss_answer(
                topic=topic,
                user_message=question,
                relevant_chunks=relevant_chunks,
                question_case=question_case,
            )
        return answer

    @staticmethod
    def _trim_chunk(chunk: str, limit: int = 150) -> str:
        text = (chunk or "").strip()
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "..."

    @staticmethod
    def _tokenize_korean(text: str) -> List[str]:
        raw_tokens = re.findall(r"[0-9A-Za-z가-힣]{2,}", (text or "").lower())
        stopwords = {
            "그냥", "정말", "진짜", "이거", "저거", "그거", "그리고", "하지만", "그래서", "대한", "관련",
            "이야기", "내용", "질문", "토론", "책", "도서", "저자", "현재", "사용자", "메시지",
        }
        return [token for token in raw_tokens if token not in stopwords]

    @classmethod
    def _select_relevant_chunks(cls, user_message: str, chunks: List[str], top_k: int = 3) -> List[str]:
        if not chunks:
            return []
        query_tokens = cls._tokenize_korean(user_message)
        if not query_tokens:
            return chunks[:top_k]

        scored: List[tuple[int, int, str]] = []
        for idx, chunk in enumerate(chunks):
            low = (chunk or "").lower()
            token_score = sum(1 for token in query_tokens if token in low)
            scored.append((token_score, -idx, chunk))

        scored.sort(reverse=True)
        selected = [chunk for score, _neg_idx, chunk in scored if score > 0][:top_k]
        if selected:
            return selected
        return chunks[:top_k]

    @staticmethod
    def _infer_stance(user_message: str) -> str:
        message = (user_message or "").lower()
        if any(keyword in message for keyword in ["반대", "문제", "한계", "비판", "비판적"]):
            return "반대"
        if any(keyword in message for keyword in ["찬성", "동의", "좋다", "타당", "맞다"]):
            return "찬성"
        return "중립"

    @classmethod
    def _compose_fallback_discuss_answer(
        cls,
        topic: str,
        user_message: str,
        relevant_chunks: List[str],
        question_case: str = "",
    ) -> str:
        message = (user_message or "").strip()
        lower = message.lower()
        resolved_case = question_case or cls._classify_discussion_case(message)
        evidence = cls._trim_chunk(relevant_chunks[0], 170) if relevant_chunks else ""
        evidence = re.sub(r"\[(사전 도서 분석 노트|근거 컨텍스트|페르소나 라우팅)\]\s*", "", evidence)
        evidence = re.sub(r"(도서 정보|토론 주제|핵심 맥락|답변 방향|참고 근거|사전 분석 요약|웹 근거 활용 여부)\s*:\s*", "", evidence)
        evidence = re.sub(r"[^\.!?。\n]*를 바탕으로 진행하는 토론입니다[\.!?。]?", " ", evidence)
        evidence = re.sub(r"이번 대화에서는[^\n]*", " ", evidence)
        evidence = re.sub(r"참고 배경은[^\n]*", " ", evidence)
        evidence = re.sub(r"답변은[^\n]*방향으로 정리합니다[\.!?。]?", " ", evidence)
        evidence = re.sub(r"질문 의도에 직접 답하고[^\n]*", " ", evidence)
        evidence = re.sub(r"중립적이고 자연스러운 말투[^\n]*", " ", evidence)
        evidence = re.sub(r"\s+", " ", evidence).strip(" -\n\t")
        topic_label = "이 책"

        if resolved_case == "opinion_statement" or any(token in lower for token in ["라고 생각", "내 생각", "같아", "같아요", "거든", "라고 봐", "라고느껴"]):
            return (
                "그렇게 느낄 수 있어요. 현실에서는 성공한 사람이 더 안정적이고 행복해 보이는 경우가 많으니까요.\n"
                "다만 이 책은 행복을 성과의 결과라기보다, 삶을 받아들이고 해석하는 태도와 기준의 문제로 더 가깝게 봅니다.\n"
                "그래서 성공이 곧 행복인지보다, 성공이 없어도 삶을 지탱하는 기준이 무엇인지까지 같이 묻는 책으로 읽는 편이 더 자연스럽습니다."
            )

        if resolved_case == "author_intent" or any(token in lower for token in ["저자가", "가장 중요", "중요하게 말", "핵심 메시지"]):
            return (
                "저자가 이 책에서 가장 중요하게 붙드는 건, 내용을 아는 데서 멈추지 않고 자기 기준으로 다시 생각해보라는 점에 가깝습니다.\n"
                "특히 책 전체 흐름을 보면, 단순 정보 전달보다 독자의 판단과 해석을 더 중요하게 다루고 있습니다.\n"
                "그래서 이 책은 정답을 주기보다 무엇을 붙잡고 읽어야 하는지 스스로 정리하게 만드는 쪽에 더 가깝습니다."
            )

        if resolved_case == "summary" or any(token in lower for token in ["처음 읽", "쉽게 설명", "쉽게설명"]):
            return (
                "이 책을 처음 읽는 사람 기준으로 보면, 한 가지 결론을 밀어붙이기보다 중요한 질문을 계속 붙들게 만드는 책에 가깝습니다.\n"
                "핵심 메시지가 반복되는 대목을 중심으로 읽으면 저자가 왜 이 주제를 강조하는지 훨씬 쉽게 들어옵니다.\n"
                "그래서 처음에는 세부 정보보다, 저자가 독자에게 어떤 시선과 기준을 남기려 하는지부터 잡고 읽는 게 좋습니다."
            )

        if resolved_case == "interpretation" or any(token in lower for token in ["생각해볼", "생각해볼 만", "더 생각"]):
            return (
                "이 책을 읽고 더 생각해볼 지점은, 책의 메시지를 그냥 받아들이는 대신 내 삶과 판단 기준에 어떻게 연결할지입니다.\n"
                "특히 본문에서 반복되는 설명은 저자의 주장보다 독자 자신의 해석을 더 요구하는 대목으로 읽힙니다.\n"
                "그래서 읽고 나서는 이 책이 맞는지 틀린지보다, 내게 어떤 질문을 남겼는지를 먼저 정리해보는 편이 좋습니다."
            )

        if resolved_case == "key_points" or any(token in lower for token in ["눈여겨", "부분", "포인트", "주목"]):
            return (
                "이 책에서는 저자가 반복해서 강조하는 표현과, 그 주장을 뒷받침하는 사례나 설명을 같이 보는 게 중요합니다.\n"
                "특히 핵심 개념이 드러나는 대목은 이 책 전체 방향을 이해하는 실마리가 됩니다.\n"
                "그래서 한 문장만 따로 떼어 보기보다, 어떤 맥락에서 그 말이 나오는지까지 함께 따라가면 훨씬 선명하게 읽힙니다."
            )

        if any(token in lower for token in ["요약", "핵심", "정리"]):
            return (
                "이 책을 한 문장으로 요약하면, 단순한 정보가 아니라 "
                "실제 판단 기준으로 바꿔보라는 제안에 가깝습니다. "
                f"특히 '{evidence or '핵심 맥락이 반복적으로 제시됩니다.'}'라는 대목에서 그 방향이 또렷하게 드러납니다. "
                "그래서 읽고 나면 무엇이 맞는지보다, 나는 어떤 기준으로 선택할지를 더 오래 생각하게 됩니다."
            )

        if resolved_case == "interpretation" or any(token in lower for token in ["왜", "이유", "의도", "의미", "해석"]):
            return (
                "좋은 질문이에요. 이 지점은 이 책에서 독자가 단순 정보가 아니라 "
                "판단의 기준을 얻도록 설계된 부분으로 읽힙니다. "
                f"문맥 근거로는 '{evidence or '핵심 개념을 반복해 강조합니다.'}'가 대표적입니다. "
                "즉, 저자의 의도는 결론을 강요하기보다 스스로 비교하고 선택하게 만드는 데 가깝습니다."
            )

        if resolved_case == "practical_application" or any(token in lower for token in ["어떻게", "적용", "실천", "방법", "습관"]):
            return (
                "실행 관점으로 답하면, 이 책은 한 번에 크게 바꾸기보다 "
                "작은 단위의 반복으로 옮기는 방식이 가장 현실적입니다. "
                f"책에서도 '{evidence or '작은 행동 단위의 지속을 강조합니다.'}'처럼 부담을 낮춘 실천을 강조합니다. "
                "오늘 바로 할 수 있는 최소 행동 1개를 정하고 1주일만 기록해보면 체감이 빨라집니다."
            )

        if resolved_case == "criticism" or any(token in lower for token in ["비판", "한계", "문제", "아쉬운"]):
            return (
                "비판적으로 보면 이 책의 장점은 명확하지만, "
                "개인 상황 차이를 충분히 반영하지 못하는 구간이 있을 수 있습니다. "
                f"근거 문맥 기준으로는 '{evidence or '일반화된 조언이 반복되는 부분'}'이 한계 포인트입니다. "
                "그래도 핵심 원칙 자체는 유효하니, 본인 상황에 맞게 강도를 조절해서 읽는 게 좋습니다."
            )

        if resolved_case == "preference":
            return cls._build_preference_clarification_answer(relevant_chunks)

        return (
            "이 질문은 이 책을 내 판단 기준과 연결해서 읽을 때 더 선명해집니다. "
            f"책에서는 '{evidence or '핵심 메시지가 일관되게 유지됩니다.'}'처럼 같은 방향을 반복해서 보여줍니다. "
            "그래서 단일한 정답을 찾기보다, 내 상황에서 어떤 기준을 세울지부터 점검해보는 쪽이 더 자연스럽습니다."
        )

    @classmethod
    def _localize_recommend_text(cls, text: str) -> str:
        result = text
        for source in sorted(cls.RECOMMEND_TEXT_KO_MAP.keys(), key=len, reverse=True):
            target = cls.RECOMMEND_TEXT_KO_MAP[source]
            pattern = re.compile(rf"\b{re.escape(source)}\b", re.IGNORECASE)
            result = pattern.sub(target, result)
        return result

    @staticmethod
    def _normalize_int_list(raw: object) -> List[int]:
        if not isinstance(raw, list):
            return []
        result: List[int] = []
        for value in raw:
            if isinstance(value, int):
                result.append(value)
        return result

    def get_routing_config(self) -> Dict[str, Dict[str, str]]:
        config: Dict[str, Dict[str, str]] = {}
        for task, provider in self.task_provider_map.items():
            gateway = self.gateways.get(provider)
            config[task] = {
                "provider": provider,
                "model": getattr(gateway, "model_name", ""),
                "enabled": str(bool(gateway and gateway.enabled)).lower(),
            }
        return config

    def get_last_call_meta(self, task: str) -> Dict[str, str]:
        return dict(
            self.last_call_meta.get(
                task,
                {"provider": "fallback", "model": "rule-based", "fallback_reason": "meta_unavailable"},
            )
        )

    def _generate_json(
        self,
        task: str,
        system_prompt: str,
        user_prompt: str,
        json_rule: str,
        temperature: float = 0.3,
        max_output_tokens: int = 700,
        use_web_search: bool = False,
        web_search_max_uses: int = 1,
    ) -> Dict | None:
        if self.single_gateway is not None:
            payload = self.single_gateway.generate_json(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                json_rule=json_rule,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                use_web_search=use_web_search,
                web_search_max_uses=web_search_max_uses,
            )
            if payload is None:
                self.last_call_meta[task] = {
                    "provider": "fallback",
                    "model": "rule-based",
                    "fallback_reason": getattr(self.single_gateway, "last_error_code", "") or "provider_error",
                }
                if task == "discuss":
                    self.last_call_meta[task]["web_search_used"] = "false"
                    self.last_call_meta[task]["web_search_reference_count"] = "0"
            else:
                self.last_call_meta[task] = {
                    "provider": getattr(self.single_gateway, "provider", "gemini"),
                    "model": getattr(self.single_gateway, "model_name", ""),
                }
                if task == "discuss":
                    self.last_call_meta[task]["web_search_used"] = str(
                        bool(getattr(self.single_gateway, "last_web_search_used", False))
                    ).lower()
                    self.last_call_meta[task]["web_search_reference_count"] = str(
                        len(getattr(self.single_gateway, "last_web_search_references", []) or [])
                    )
            return payload

        preferred = self.task_provider_map.get(task, "gemini")
        provider_order = [preferred] + [name for name in ("claude", "gemini", "openai") if name != preferred]
        if task in {"recommend", "curator"}:
            # 추천/큐레이터는 첫 응답 속도를 우선: 설정된 1순위 provider만 시도
            provider_order = [preferred]
        if task == "discuss":
            # 책 토론은 Anthropic Web Search를 사용하기 위해 Claude 경로를 우선/고정한다.
            if use_web_search:
                provider_order = ["claude"]
            else:
                # 웹검색 미사용이라도 토론 품질 일관성을 위해 Claude를 1순위로 고정
                provider_order = ["claude"] + [name for name in ("gemini", "openai") if name != "claude"]
        attempt_logs: List[str] = []

        for provider in provider_order:
            gateway = self.gateways.get(provider)
            if gateway is None:
                attempt_logs.append(f"{provider}:gateway_missing")
                continue
            if not gateway.enabled:
                attempt_logs.append(f"{provider}:gateway_disabled")
                continue

            # task별 모델명을 동적으로 적용 (게이트웨이 간 모델명 충돌 방지)
            gateway.model_name = get_task_model_name(task, provider)

            payload = gateway.generate_json(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                json_rule=json_rule,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                use_web_search=use_web_search,
                web_search_max_uses=web_search_max_uses,
            )
            if payload is None:
                error_code = getattr(gateway, "last_error_code", "") or "provider_error"
                attempt_logs.append(f"{provider}:{error_code}")
                continue

            self.last_call_meta[task] = {
                "provider": provider,
                "model": getattr(gateway, "model_name", ""),
            }
            if task == "discuss":
                self.last_call_meta[task]["web_search_used"] = str(
                    bool(getattr(gateway, "last_web_search_used", False))
                ).lower()
                self.last_call_meta[task]["web_search_reference_count"] = str(
                    len(getattr(gateway, "last_web_search_references", []) or [])
                )
            return payload

        preferred_attempt = next((item for item in attempt_logs if item.startswith(f"{preferred}:")), "")
        selected_attempt = preferred_attempt or (attempt_logs[0] if attempt_logs else "")
        reason_code = "all_providers_failed"
        if ":" in selected_attempt:
            reason_code = selected_attempt.split(":", 1)[1] or reason_code

        self.last_call_meta[task] = {
            "provider": "fallback",
            "model": "rule-based",
            "fallback_reason": reason_code,
            "provider_attempts": ",".join(attempt_logs[:6]),
        }
        if task == "discuss":
            self.last_call_meta[task]["web_search_used"] = "false"
            self.last_call_meta[task]["web_search_reference_count"] = "0"
        return None

    def _generate_text(
        self,
        task: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
        max_output_tokens: int = 700,
        use_web_search: bool = False,
        web_search_max_uses: int = 1,
    ) -> str | None:
        if self.single_gateway is not None:
            text = self.single_gateway.generate_text(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                use_web_search=use_web_search,
                web_search_max_uses=web_search_max_uses,
            )
            if text is None:
                self.last_call_meta[task] = {
                    "provider": "fallback",
                    "model": "rule-based",
                    "fallback_reason": getattr(self.single_gateway, "last_error_code", "") or "provider_error",
                }
                if task == "discuss":
                    self.last_call_meta[task]["web_search_used"] = "false"
                    self.last_call_meta[task]["web_search_reference_count"] = "0"
            else:
                self.last_call_meta[task] = {
                    "provider": getattr(self.single_gateway, "provider", "gemini"),
                    "model": getattr(self.single_gateway, "model_name", ""),
                }
                if task == "discuss":
                    self.last_call_meta[task]["web_search_used"] = str(
                        bool(getattr(self.single_gateway, "last_web_search_used", False))
                    ).lower()
                    self.last_call_meta[task]["web_search_reference_count"] = str(
                        len(getattr(self.single_gateway, "last_web_search_references", []) or [])
                    )
            return text

        preferred = self.task_provider_map.get(task, "claude")
        provider_order = [preferred] + [name for name in ("claude", "gemini", "openai") if name != preferred]
        if task == "discuss":
            provider_order = ["claude"] + [name for name in ("gemini", "openai") if name != "claude"]

        for provider in provider_order:
            gateway = self.gateways.get(provider)
            if gateway is None or not gateway.enabled:
                continue

            gateway.model_name = get_task_model_name(task, provider)
            text = gateway.generate_text(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                use_web_search=use_web_search,
                web_search_max_uses=web_search_max_uses,
            )
            if text is None:
                continue

            self.last_call_meta[task] = {
                "provider": provider,
                "model": getattr(gateway, "model_name", ""),
            }
            if task == "discuss":
                self.last_call_meta[task]["web_search_used"] = str(
                    bool(getattr(gateway, "last_web_search_used", False))
                ).lower()
                self.last_call_meta[task]["web_search_reference_count"] = str(
                    len(getattr(gateway, "last_web_search_references", []) or [])
                )
            return text

        return None
