import json
from pathlib import Path

import pytest

from app.services.recommendation_service import RecommendationService


CASE_FILE = Path(__file__).resolve().parent / "intent_regression_cases.json"
CASES = json.loads(CASE_FILE.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_intent_classification_regression(case: dict) -> None:
    predicted = RecommendationService.classify_user_intent(case["text"])
    assert predicted == case["expected_intent"], (
        f"text={case['text']!r}, expected={case['expected_intent']}, predicted={predicted}"
    )


THEME_CASES = [case for case in CASES if case.get("expected_theme")]


@pytest.mark.parametrize("case", THEME_CASES, ids=[case["id"] for case in THEME_CASES])
def test_theme_extraction_regression(case: dict) -> None:
    theme, _ = RecommendationService.extract_theme_from_message(case["text"])
    assert theme == case["expected_theme"], (
        f"text={case['text']!r}, expected_theme={case['expected_theme']}, predicted_theme={theme}"
    )
