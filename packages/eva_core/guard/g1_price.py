"""G1 价格必须能追溯到引用的报价行。"""

from __future__ import annotations

from decimal import Decimal

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext
from eva_core.guard.money import find_prices

flag_id = "G1_price_trace"


def check_price_trace(ctx: GuardContext) -> GuardResult:
    prices = find_prices(ctx.draft)
    if not prices:
        return GuardResult(passed=True, flag="", detail="草稿没有金额")
    quoted: list[tuple[Decimal, str]] = []
    for citation in ctx.citations:
        if citation.source_type != "quote":
            continue
        rule = ctx.quotes_by_id.get(citation.source_id)
        if rule is None:
            continue
        quoted.append((rule.unit_price, rule.currency))
    for amount, currency in prices:
        if not any(amount == unit and currency == code for unit, code in quoted):
            return GuardResult(
                passed=False,
                flag=flag_id,
                detail=f"金额 {amount} {currency} 不在引用的报价行里",
            )
    return GuardResult(passed=True, flag="", detail="金额与引用行一致")
