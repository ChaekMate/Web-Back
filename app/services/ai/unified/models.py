from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class BookCandidate:
    id: int
    title: str
    author: str = ""
    theme: str = ""
    category: str = ""
    summary: str = ""


@dataclass
class RecommendRequest:
    user_message: str
    profile_summary: str = ""
    candidates: List[BookCandidate] = field(default_factory=list)
    top_k: int = 3


@dataclass
class RecommendResult:
    analysis: str
    recommended_ids: List[int]
    reasons: Dict[int, str]


@dataclass
class CompareRequest:
    profile_summary: str
    books: List[BookCandidate]


@dataclass
class CompareBookInsight:
    book_id: int
    fit_score: float
    pros: List[str]
    cons: List[str]


@dataclass
class CompareResult:
    winner_book_id: int
    summary: str
    insights: List[CompareBookInsight]


@dataclass
class DiscussRequest:
    topic: str
    user_message: str
    context_chunks: List[str] = field(default_factory=list)
    recent_dialogue: str = ""
    use_web_search: bool = False
    web_search_max_uses: int = 1
    current_question: str = ""
    question_case: str = ""
    persona_name: str = ""
    persona_instruction: str = ""


@dataclass
class DiscussResult:
    stance: str
    answer: str
    references: List[str]


@dataclass
class CuratorCommentRequest:
    book: BookCandidate
    curator_name: str
    curator_specialty: str


@dataclass
class CuratorCommentResult:
    comment: str
