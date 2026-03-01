#!/usr/bin/env python3
"""Intent/theme regression evaluator for local QA before deployment."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.recommendation_service import RecommendationService


def load_cases(path: Path) -> list[dict]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload.get("cases") or []
    if not isinstance(cases, list):
        raise ValueError("Invalid cases format: 'cases' must be a list")
    return [case for case in cases if isinstance(case, dict) and case.get("text")]


def evaluate_intent(cases: list[dict]) -> tuple[int, int, list[dict], Counter]:
    total = len(cases)
    passed = 0
    failures: list[dict] = []
    confusion: Counter = Counter()

    for case in cases:
        text = str(case["text"])
        expected = str(case.get("expected_intent", ""))
        predicted = RecommendationService.classify_user_intent(text)
        confusion[(expected, predicted)] += 1
        if predicted == expected:
            passed += 1
        else:
            failures.append(
                {
                    "id": case.get("id", "-"),
                    "text": text,
                    "expected_intent": expected,
                    "predicted_intent": predicted,
                }
            )

    return passed, total, failures, confusion


def evaluate_theme(cases: list[dict]) -> tuple[int, int, list[dict]]:
    theme_cases = [case for case in cases if case.get("expected_theme")]
    total = len(theme_cases)
    passed = 0
    failures: list[dict] = []

    for case in theme_cases:
        text = str(case["text"])
        expected_theme = str(case["expected_theme"])
        predicted_theme, _ = RecommendationService.extract_theme_from_message(text)
        if predicted_theme == expected_theme:
            passed += 1
        else:
            failures.append(
                {
                    "id": case.get("id", "-"),
                    "text": text,
                    "expected_theme": expected_theme,
                    "predicted_theme": predicted_theme,
                }
            )

    return passed, total, failures


def print_confusion(confusion: Counter) -> None:
    if not confusion:
        return
    labels = sorted({exp for exp, _ in confusion.keys()} | {pred for _, pred in confusion.keys()})
    header = "expected\\pred".ljust(14) + " ".join(label.rjust(10) for label in labels)
    print("\n[Intent Confusion]")
    print(header)
    for expected in labels:
        row = expected.ljust(14)
        for predicted in labels:
            row += str(confusion.get((expected, predicted), 0)).rjust(10)
        print(row)


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate intent/theme regression cases")
    parser.add_argument(
        "--case-file",
        default=str(Path(__file__).resolve().parent.parent / "tests" / "intent_regression_cases.json"),
        help="Path to regression case JSON",
    )
    parser.add_argument("--show-failures", action="store_true", help="Print detailed failure cases")
    args = parser.parse_args()

    case_file = Path(args.case_file)
    if not case_file.exists():
        print(f"case file not found: {case_file}")
        return 2

    cases = load_cases(case_file)

    intent_passed, intent_total, intent_failures, confusion = evaluate_intent(cases)
    theme_passed, theme_total, theme_failures = evaluate_theme(cases)

    print("[Intent Regression]")
    print(f"passed={intent_passed}/{intent_total} ({(intent_passed / max(intent_total, 1)) * 100:.1f}%)")

    print("\n[Theme Regression]")
    print(f"passed={theme_passed}/{theme_total} ({(theme_passed / max(theme_total, 1)) * 100:.1f}%)")

    print_confusion(confusion)

    if args.show_failures:
        if intent_failures:
            print("\n[Intent Failures]")
            for failure in intent_failures:
                print(
                    f"- {failure['id']}: expected={failure['expected_intent']} predicted={failure['predicted_intent']} | {failure['text']}"
                )
        if theme_failures:
            print("\n[Theme Failures]")
            for failure in theme_failures:
                print(
                    f"- {failure['id']}: expected={failure['expected_theme']} predicted={failure['predicted_theme']} | {failure['text']}"
                )

    has_failure = bool(intent_failures or theme_failures)
    return 1 if has_failure else 0


if __name__ == "__main__":
    raise SystemExit(main())
