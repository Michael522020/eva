"""种子表列校验与报价冲突检查。"""

from __future__ import annotations

from eva_core.contracts.models import QuoteRule


def require_columns(name: str, rows: list[dict[str, str]], columns: list[str]) -> None:
    if not rows:
        raise ValueError(f"{name} 没有数据行")
    header = set(rows[0].keys())
    missing = [column for column in columns if column not in header]
    if missing:
        raise ValueError(f"{name} 缺少列: {missing}")
    for index, row in enumerate(rows, start=2):
        for column in columns:
            if not str(row.get(column, "")).strip():
                raise ValueError(f"{name} 第 {index} 行缺少必填列 {column}")


def find_quote_conflicts(rules: list[QuoteRule]) -> list[tuple[QuoteRule, QuoteRule]]:
    """同一有效键只允许一条。过期行保留，不参与冲突。"""
    seen: dict[tuple[str, str, int, int, str, str], QuoteRule] = {}
    conflicts: list[tuple[QuoteRule, QuoteRule]] = []
    for rule in rules:
        if rule.is_expired:
            continue
        key = rule.band_key
        previous = seen.get(key)
        if previous is not None:
            conflicts.append((previous, rule))
        else:
            seen[key] = rule
    return conflicts


def raise_if_quote_conflicts(rules: list[QuoteRule]) -> None:
    conflicts = find_quote_conflicts(rules)
    if conflicts:
        first = conflicts[0]
        raise ValueError(f"报价有效行冲突: {first[0].id} 与 {first[1].id}")
