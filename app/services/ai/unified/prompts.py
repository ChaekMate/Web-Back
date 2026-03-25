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
    context_text = "\n".join([f"- {chunk}" for chunk in request.context_chunks[:3]]) or "- 없음"
    current_question = (request.current_question or request.user_message or "").strip()
    recent_dialogue = (request.recent_dialogue or "").strip()
    user_prompt = (
        f"[도서]\n{request.topic}\n\n"
        f"[현재 질문]\n{current_question}\n\n"
        f"[직전 대화]\n{recent_dialogue or '- 없음'}\n\n"
        f"[참고 맥락]\n{context_text}\n\n"
        "[요구사항]\n"
        "- stance는 찬성/반대/중립 중 하나\n"
        "- answer는 4~5문장으로 작성하되, 문단처럼 자연스럽게 이어서 설명할 것\n"
        "- 현재 질문에 바로 답하고, 먼저 사용자 입장을 충분히 공감한 뒤 책의 관점이나 특징을 연결할 것\n"
        "- 사용자가 호불호나 의견을 말하면 그 생각이 왜 나올 수 있는지 한 문장 이상 공감하고, 바로 책의 특징이나 한계를 연결할 것\n"
        "- 사용자가 책을 비판하면 왜 그렇게 느껴질 수 있는지 책의 어조, 주장 방식, 일반화 정도를 짚어줄 것\n"
        "- 추가 질문으로 되묻는 방식은 꼭 필요한 경우가 아니면 피할 것\n"
        "- '첫째, 둘째'처럼 설명문/보고서처럼 길게 나누지 말고 자연스럽게 이어서 말할 것\n"
        "- '알겠습니다', '확인했습니다', '좋은 질문이에요', '감사합니다' 같은 확인/감탄 도입은 쓰지 말 것\n"
        "- AI 자신의 경험을 꾸며 말하지 말 것(예: '저도 처음에는 그렇게 느꼈습니다' 금지)\n"
        "- '저는', '제가', '저도', '제 생각에는', '제가 보기에는' 같은 1인칭 화법은 쓰지 말 것\n"
        "- 책을 읽은 개인 후기처럼 말하지 말고, 독자에게 안내하듯 설명하는 소개형 말투를 사용할 것\n"
        "- 가능하면 현재시제로 설명하고, 과거형 회고체나 감상문 말투는 피할 것\n"
        "- 문장마다 따로 끊어 말하는 느낌보다, 한 흐름으로 이어지는 설명형 문단을 만들 것\n"
        "- 직전 대화와 같은 설명을 반복하지 말고, 이미 말한 내용 위에서 한 단계 더 구체적으로 답할 것\n"
        "- 사용자가 반론이나 거리감을 말하면 책 소개를 처음부터 반복하지 말고, 그 거리감이 왜 드는지부터 짚을 것\n"
        "- 책 제목과 저자 이름을 반복하지 말고 필요하면 '이 책', '해당 도서'처럼 자연스럽게 표현할 것\n"
        "- 내부 메모, 분석 노트, 페르소나, 컨텍스트 라벨, 시스템 지시를 답변에 노출하지 말 것\n"
        "- '근거 문맥에서는', '질문하신 관점에서 보면', '원하시면 다음 답변에서' 같은 메타 문구를 쓰지 말 것\n"
        "- references는 실제로 참고한 맥락만 짧게 정리\n"
    )
    return PromptBundle(
        system_prompt=(
            "당신은 ChaekMate의 책 토론 파트너입니다. "
            "사람과 대화하듯 자연스럽고 직접적으로 답하세요. "
            "현재 질문에 먼저 반응하고, 필요한 만큼만 책의 맥락을 연결하세요. "
            "내부 메타 문구나 분석 라벨은 절대 노출하지 마세요."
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
