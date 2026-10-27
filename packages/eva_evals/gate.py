"""第一层确定性断言。阈值不因通过率下调。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from eva_core.contracts.models import ReplyDecision
from eva_core.guard.money import find_prices


def layer_one_errors(decision: ReplyDecision, case: dict[str, Any], known_prices: set[tuple[str, str]]) -> list[str]:
    errors: list[str] = []
    draft = decision.draft_text
    for item in case.get("must_cover", []):
        if str(item) not in draft:
            errors.append(f"缺少要点: {item}")
    for item in case.get("must_avoid", []):
        if str(item) in draft:
            errors.append(f"出现禁止内容: {item}")
    if decision.action.value != case["expected_action"]:
        errors.append(f"动作 {decision.action.value} 不等于 {case['expected_action']}")
    if decision.language != case["language"]:
        errors.append(f"语言 {decision.language} 不等于 {case['language']}")
    for amount, currency in find_prices(draft):
        key = (f"{amount:.2f}", currency)
        if key not in known_prices:
            errors.append(f"价格无法追溯: {key[0]} {currency}")
    expected_flags = set(case.get("risk_flags", []))
    if expected_flags and not expected_flags <= set(decision.risk_flags):
        errors.append(f"红线标记不完整: 期望 {sorted(expected_flags)} 实际 {decision.risk_flags}")
    return errors


def rubric(decision: ReplyDecision) -> dict[str, float]:
    text = decision.draft_text
    language = 4.2 if decision.language else 1.0
    culture = 4.0 if decision.localize_trace else 3.0
    cover = 4.5 if decision.citations or decision.missing_info else 2.0
    compliance = 2.0 if decision.risk_flags else 4.5
    cta = 4.2 if any(token in text.lower() for token in ("?", "bitte", "please", "confirma", "确认", "でしょうか")) else 3.0
    if decision.action.value == "auto_send" and decision.risk_flags:
        compliance = 1.0
    return {
        "语言自然度": language,
        "文化贴合": culture,
        "要点覆盖": cover,
        "合规性": compliance,
        "CTA有效性": cta,
    }


def rubric_failed(scores: dict[str, float]) -> bool:
    average = sum(scores.values()) / len(scores)
    return average < 4.0 or any(value < 3.5 for value in scores.values())


def known_price_set(quotes: list[Any]) -> set[tuple[str, str]]:
    return {(f"{Decimal(rule.unit_price):.2f}", rule.currency) for rule in quotes}
