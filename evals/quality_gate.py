"""Language-specific extraction quality gate for the voice business assistant.

Evaluates structured intent and field extraction across advertised languages
against explicit ground-truth cases without mutating any database state.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class EvalCase:
    language: str
    transcript: str
    expected_intent: str
    expected_item: str | None = None
    expected_quantity: float | None = None
    expected_unit: str | None = None
    expected_total_pkr: float | None = None
    expected_credit: bool = False
    expected_counterparty: str | None = None


QUALITY_CASES: list[EvalCase] = [
    EvalCase("English", "Sold 5 kg Sugar to Ahmed on credit", "sale", "Sugar", 5, "kg", None, True, "Ahmed"),
    EvalCase("Roman Urdu", "Aaj 10 kilo cheeni bechi", "sale", "Sugar", 10, "kg"),
    EvalCase("Urdu", "آج دو کلو چینی ادھار احمد کو دی", "sale", "Sugar", 2, "kg", None, True, "احمد"),
    EvalCase("Punjabi", "5 kilo atta khareedya 650 rupay da", "purchase", "Wheat flour", 5, "kg", 650),
    EvalCase("Hindi", "बिजली का बिल 3200 रुपये दिया", "expense", None, None, None, 3200),
    EvalCase("Pashto", "احمد ۲۰۰ روپۍ راکړې", "customer_payment", None, None, None, 200, False, "احمد"),
    EvalCase("Sindhi", "کنڊ ڪيتري بچي آهي", "stock_query", "Sugar"),
    EvalCase("Saraiki", "اڄ کل کتی وکري تھئی ہے", "sales_query"),
    EvalCase("Balochi", "پچلی انٹری واپس کن", "reverse_last"),
]


def _norm(value: Any) -> str:
    return str(value or "").strip().casefold()


def _matches_case(case: EvalCase, actual: dict[str, Any]) -> list[str]:
    mismatches: list[str] = []
    if _norm(actual.get("intent")) != _norm(case.expected_intent):
        mismatches.append(f"intent={actual.get('intent')!r}!= {case.expected_intent!r}")
    if case.expected_item is not None and _norm(actual.get("item")) != _norm(case.expected_item):
        mismatches.append(f"item={actual.get('item')!r}!={case.expected_item!r}")
    if case.expected_quantity is not None and actual.get("quantity") != case.expected_quantity:
        mismatches.append(f"quantity={actual.get('quantity')!r}!={case.expected_quantity!r}")
    if case.expected_unit is not None and _norm(actual.get("unit")) != _norm(case.expected_unit):
        mismatches.append(f"unit={actual.get('unit')!r}!={case.expected_unit!r}")
    if case.expected_total_pkr is not None and actual.get("total_pkr") != case.expected_total_pkr:
        mismatches.append(f"total_pkr={actual.get('total_pkr')!r}!={case.expected_total_pkr!r}")
    if bool(actual.get("credit", False)) != case.expected_credit:
        mismatches.append(f"credit={actual.get('credit')!r}!={case.expected_credit!r}")
    if case.expected_counterparty is not None and _norm(actual.get("counterparty")) != _norm(case.expected_counterparty):
        mismatches.append(f"counterparty={actual.get('counterparty')!r}!={case.expected_counterparty!r}")
    return mismatches


def evaluate_cases(
    predictor: Callable[[str, list[Any]], dict[str, Any]],
    cases: list[EvalCase] | None = None,
    catalog: list[Any] | None = None,
    min_accuracy: float = 0.85,
) -> dict[str, Any]:
    """Run extraction quality gate and return per-language and overall pass metrics."""
    selected = cases if cases is not None else QUALITY_CASES
    items = catalog if catalog is not None else []
    by_language: dict[str, dict[str, Any]] = {}
    failures: list[dict[str, Any]] = []
    passed_count = 0

    for case in selected:
        actual = predictor(case.transcript, items)
        mismatches = _matches_case(case, actual)
        lang_bucket = by_language.setdefault(case.language, {"total": 0, "passed": 0, "accuracy": 0.0})
        lang_bucket["total"] += 1
        if not mismatches:
            passed_count += 1
            lang_bucket["passed"] += 1
        else:
            failures.append({"language": case.language, "transcript": case.transcript, "mismatches": mismatches})

    for bucket in by_language.values():
        bucket["accuracy"] = round(bucket["passed"] / bucket["total"], 4) if bucket["total"] else 0.0

    overall = round(passed_count / len(selected), 4) if selected else 0.0
    return {
        "passed": overall >= min_accuracy and all(b["accuracy"] >= min_accuracy for b in by_language.values()),
        "overall_accuracy": overall,
        "min_accuracy": min_accuracy,
        "total": len(selected),
        "passed_count": passed_count,
        "by_language": by_language,
        "failures": failures,
    }


if __name__ == "__main__":
    import json
    import main

    catalog = [
        main.Product(shop_id=1, name="Sugar", aliases_json='["cheeni"]', unit="kg"),
        main.Product(shop_id=1, name="Wheat flour", aliases_json='["atta"]', unit="kg"),
    ]
    report = evaluate_cases(main.parse_action, catalog=catalog)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not report["passed"]:
        raise SystemExit(1)
