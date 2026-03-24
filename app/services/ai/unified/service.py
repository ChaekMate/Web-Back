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
        prompt = build_discuss_prompt(request)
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
                f"[현재 질문]\n{request.user_message}\n\n"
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
                return self._fallback_discuss(request)

        stance = str(payload.get("stance", "중립")).strip() or "중립"
        answer = str(payload.get("answer", "")).strip() or "근거 기반 토론 답변을 생성하지 못했습니다."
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

    def _fallback_discuss(self, request: DiscussRequest) -> DiscussResult:
        relevant_chunks = self._select_relevant_chunks(request.user_message, request.context_chunks, top_k=3)
        short_refs = [self._trim_chunk(chunk, 130) for chunk in relevant_chunks[:3]]
        stance = self._infer_stance(request.user_message)
        answer = self._compose_fallback_discuss_answer(
            topic=request.topic,
            user_message=request.user_message,
            relevant_chunks=relevant_chunks,
        )
        return DiscussResult(stance=stance, answer=answer, references=short_refs)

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
    ) -> str:
        message = (user_message or "").strip()
        lower = message.lower()
        evidence = cls._trim_chunk(relevant_chunks[0], 170) if relevant_chunks else ""

        if any(token in lower for token in ["요약", "핵심", "정리"]):
            return (
                f"질문하신 요약 관점에서 보면, '{topic}'의 핵심은 한 문장으로 "
                "주요 문제를 인식하고 실제 선택 기준으로 연결하라는 점입니다. "
                f"근거 문맥에서는 '{evidence or '핵심 맥락이 반복적으로 제시됩니다.'}'라는 흐름이 보입니다. "
                "원하시면 다음 답변에서 3개 포인트만 더 압축해 드릴게요."
            )

        if any(token in lower for token in ["왜", "이유", "의도", "의미", "해석"]):
            return (
                f"좋은 질문이에요. 이 지점은 '{topic}'에서 독자가 단순 정보가 아니라 "
                "판단의 기준을 얻도록 설계된 부분으로 읽힙니다. "
                f"문맥 근거로는 '{evidence or '핵심 개념을 반복해 강조합니다.'}'가 대표적입니다. "
                "즉, 저자의 의도는 결론을 강요하기보다 스스로 비교하고 선택하게 만드는 데 가깝습니다."
            )

        if any(token in lower for token in ["어떻게", "적용", "실천", "방법", "습관"]):
            return (
                f"실행 관점으로 답하면, '{topic}'은 한 번에 크게 바꾸기보다 "
                "작은 단위의 반복으로 옮기는 방식이 가장 현실적입니다. "
                f"근거 문맥에서는 '{evidence or '작은 행동 단위의 지속을 강조합니다.'}'라는 방향이 보입니다. "
                "오늘 바로 할 수 있는 최소 행동 1개를 정하고 1주일만 기록해보면 체감이 빨라집니다."
            )

        if any(token in lower for token in ["비판", "한계", "문제", "아쉬운"]):
            return (
                f"비판적으로 보면 '{topic}'의 장점은 명확하지만, "
                "개인 상황 차이를 충분히 반영하지 못하는 구간이 있을 수 있습니다. "
                f"근거 문맥 기준으로는 '{evidence or '일반화된 조언이 반복되는 부분'}'이 한계 포인트입니다. "
                "그래도 핵심 원칙 자체는 유효하니, 본인 상황에 맞게 강도를 조절해서 읽는 게 좋습니다."
            )

        return (
            f"질문하신 내용은 '{topic}'의 핵심 흐름과 연결해서 보면 더 분명해집니다. "
            f"현재 문맥에서는 '{evidence or '핵심 메시지가 일관되게 유지됩니다.'}'가 직접적인 근거예요. "
            "정리하면, 지금 질문은 단일 정답보다 상황별 선택 기준을 세우는 방식으로 접근하는 게 가장 정확합니다."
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
