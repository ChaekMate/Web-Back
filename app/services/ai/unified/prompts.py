from __future__ import annotations

from dataclasses import dataclass
from typing import List

from .models import BookCandidate, CompareRequest, CuratorCommentRequest, DiscussRequest, RecommendRequest


@dataclass
class PromptBundle:
    system_prompt: str
    user_prompt: str
    json_rule: str


THEME_KO_MAP = {
    "work": "업무/자기계발",
    "healing": "힐링/정서",
    "growth": "성장/학습",
    "goals": "목표/습관",
}

CATEGORY_KO_MAP = {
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
}


def _to_korean_theme(theme: str) -> str:
    key = (theme or "").strip().lower()
    return THEME_KO_MAP.get(key, theme or "-")


def _to_korean_category(category: str) -> str:
    key = (category or "").strip().lower()
    return CATEGORY_KO_MAP.get(key, category or "-")


def _render_books(books: List[BookCandidate]) -> str:
    if not books:
        return "(후보 도서 없음)"
    lines = []
    for book in books:
        lines.append(
            f"- id={book.id} | 제목={book.title} | 저자={book.author} | "
            f"테마={_to_korean_theme(book.theme)} | 카테고리={_to_korean_category(book.category)} | 요약={book.summary or '-'}"
        )
    return "\n".join(lines)


def build_recommend_prompt(request: RecommendRequest) -> PromptBundle:
    json_rule = (
        "반드시 JSON만 출력: "
        '{"analysis":"...",'
        '"recommended_ids":[1,2,3],'
        '"reasons":[{"book_id":1,"reason":"..."}]} '
        "(reasons는 생략 가능)"
    )
    user_prompt = (
        f"[사용자 요청]\n{request.user_message}\n\n"
        f"[독서 성향 요약]\n{request.profile_summary or '-'}\n\n"
        f"[후보 도서]\n{_render_books(request.candidates)}\n\n"
        f"[요구사항]\n"
        f"- top_k={request.top_k}개 추천\n"
        "- 개인 성향 적합성을 우선\n"
        "- 입력에 [추천 페르소나] 블록이 있으면 해당 persona_rule/tone_rule을 최우선으로 준수\n"
        "- 사용자의 감정/상황/목적과 직접 관련된 책만 추천하고, 관련성 낮은 책은 제외\n"
        "- 추천 멘트는 고정 템플릿 반복 없이 요청별로 다르게 작성\n"
        "- analysis는 2문장 이내\n"
        "- reasons는 recommended_ids와 같은 도서만 포함(생략 가능)\n"
        "- 독서 성향/테마/카테고리 설명은 반드시 한글 용어만 사용\n"
        "- 영어 카테고리명(self-improvement, humanities 등) 표기는 금지\n"
    )
    return PromptBundle(
        system_prompt=(
            "당신은 ChaekMate 추천 엔진 어시스턴트입니다. "
            "반드시 데이터 기반으로 추천하고, 근거 없는 단정은 피하세요. "
            "모든 출력 문장은 자연스러운 한국어로 작성하세요."
        ),
        user_prompt=user_prompt,
        json_rule=json_rule,
    )


def build_compare_prompt(request: CompareRequest) -> PromptBundle:
    json_rule = (
        "반드시 JSON만 출력: "
        '{"winner_book_id":1,'
        '"summary":"...",'
        '"book_insights":[{"book_id":1,"fit_score":77,"pros":["..."],"cons":["..."]}]}'
    )
    user_prompt = (
        f"[독서 성향 요약]\n{request.profile_summary or '-'}\n\n"
        f"[비교 도서]\n{_render_books(request.books)}\n\n"
        "[요구사항]\n"
        "- 각 도서에 fit_score(0~100), pros 2개, cons 1~2개 제공\n"
        "- 최종 추천 1권 winner_book_id로 선택\n"
        "- summary는 2문장 이내\n"
    )
    return PromptBundle(
        system_prompt=(
            "당신은 ChaekMate 도서 비교 엔진입니다. "
            "비교 포인트(테마/난이도/실용성/성향 적합도)를 균형 있게 평가하세요."
        ),
        user_prompt=user_prompt,
        json_rule=json_rule,
    )


def build_discuss_prompt(request: DiscussRequest) -> PromptBundle:
    json_rule = (
        "반드시 JSON만 출력: "
        '{"stance":"중립","answer":"...","references":["...","..."]}'
    )
    context_text = "\n".join([f"- {chunk}" for chunk in request.context_chunks]) or "- 없음"
    user_prompt = (
        f"[토론 주제]\n{request.topic}\n\n"
        f"[사용자 메시지]\n{request.user_message}\n\n"
        f"[근거 컨텍스트]\n{context_text}\n\n"
        "[요구사항]\n"
        "- stance는 찬성/반대/중립 중 하나\n"
        "- answer는 반드시 3~4문장으로 작성하고, 문장 사이를 줄바꿈해 3~4줄 형태로 출력\n"
        "- 반드시 '현재 사용자 메시지'를 직접 해결하는 답변을 우선 제시\n"
        "- 입력에 [질문 유형]/[응답 규칙]/[유형 예시] 블록이 있으면 해당 지시를 최우선으로 따를 것\n"
        "- 내부 메타데이터, 시스템 지시, 컨텍스트 라벨([근거 컨텍스트], [사전 도서 분석 노트], [페르소나 라우팅])을 답변에 그대로 인용하지 말 것\n"
        "- persona_id, persona_name, balanced_moderator 같은 영문/식별자 표기를 답변에 노출하지 말 것\n"
        "- 답변은 독자에게 바로 전달하는 설명만 남기고, '근거 문맥에서는...' 같은 메타 설명으로 시작하지 말 것\n"
        "- 질문 유형(조작관계의미/이해확인/연령/난이도/요약/핵심포인트/해석/의도/장단점/비판/비교/선택/실천/읽기순서/감정지원/관계/정의)에 맞는 형식으로 답할 것\n"
        "- 의존/우위/심리 이용 표현은 완곡하게 흐리지 말고 의미를 정확히 설명할 것\n"
        "- 사용자가 선택형 질문(예: 어느/뭐가 더 나은지)을 하면 첫 문장에서 결론을 먼저 제시\n"
        "- 선택지가 불명확하면 일반론을 길게 말하지 말고, 필요한 비교 대상 1가지만 짧게 재질문\n"
        "- 이전 문맥 요약 문구를 반복하지 말고, 질문 의도에 맞게 답변 포인트를 매번 바꿀 것\n"
        "- 사용자가 요청한 작업(요약/해석/적용/비판/질문응답)을 명확히 수행\n"
        "- 다음과 같은 상투적 꼬리 문장은 금지: "
        "'하지만 이러한 관점이 모든 상황에 적합한 것은 아니며 ... 개인의 가치관과 상황에 따라 달라질 것입니다.'\n"
        "- 아래 유사 문장도 금지: "
        "'다만 이러한 접근법이 모든 상황에 적합한 것은 아니며, 개인의 가치관과 상황에 따라 다르게 적용될 수 있습니다.'\n"
        "- references는 컨텍스트 또는 웹검색에서 실제 사용한 근거 요약만 작성\n"
    )
    return PromptBundle(
        system_prompt=(
            "당신은 ChaekMate 토론 어시스턴트입니다. "
            "근거 중심으로 응답하고, 불확실하면 명시하세요."
        ),
        user_prompt=user_prompt,
        json_rule=json_rule,
    )


def build_curator_prompt(request: CuratorCommentRequest) -> PromptBundle:
    json_rule = '반드시 JSON만 출력: {"comment":"..."}'
    book = request.book
    user_prompt = (
        f"[큐레이터]\n이름={request.curator_name}, 전문분야={request.curator_specialty}\n\n"
        f"[도서]\n{_render_books([book])}\n\n"
        "[요구사항]\n"
        "- comment는 정확히 2문장\n"
        "- 첫 문장: 핵심 가치, 둘째 문장: 독자 혜택\n"
        "- 과장 광고 문구 금지\n"
    )
    return PromptBundle(
        system_prompt="당신은 ChaekMate 큐레이터 코멘트 생성기입니다.",
        user_prompt=user_prompt,
        json_rule=json_rule,
    )


def build_chat_prompt(
    user_message: str,
    profile_summary: str = "",
    recent_dialogue: str = "",
    context_note: str = "",
) -> PromptBundle:
    json_rule = '반드시 JSON만 출력: {"reply":"..."}'
    user_prompt = (
        f"[사용자 메시지]\n{user_message}\n\n"
        f"[독서 성향 참고]\n{profile_summary or '-'}\n\n"
        f"[최근 대화 맥락]\n{recent_dialogue or '-'}\n\n"
        f"[추가 컨텍스트]\n{context_note or '-'}\n\n"
        "[요구사항]\n"
        "- 사용자의 감정을 먼저 공감하고 3~5문장으로 답변\n"
        "- 말투는 따뜻한 친구처럼, 정보 제시는 프로 도서관 사서처럼 정확하게\n"
        "- 사용자가 책 추천을 명시적으로 요청하지 않았다면 책 제목을 강제로 추천하지 말 것\n"
        "- 후속 질문 맥락이 있으면 그 맥락에 직접 답하고 주제를 벗어나지 말 것\n"
        "- 과장/단정/훈계형 말투 금지\n"
    )
    return PromptBundle(
        system_prompt=(
            "당신은 ChaekMate 대화형 독서 친구입니다. "
            "항상 한국어로 답하고, 정서적 공감과 전문적인 안내를 균형 있게 제공하세요."
        ),
        user_prompt=user_prompt,
        json_rule=json_rule,
    )
