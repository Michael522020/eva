"""G2 不得低于底价。"""

from __future__ import annotations

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext
from eva_core.guard.money import find_prices

flag_id = "G2_below_floor"


def check_floor(ctx: GuardContext) -> GuardResult:
    prices = find_prices(ctx.draft)
    cited = [
        ctx.quotes_by_id[item.source_id]
        for item in ctx.citations
        if item.source_type == "quote" and item.source_id in ctx.quotes_by_id
    ]
    for amount, currency in prices:
        applicable = [rule for rule in cited if rule.currency == currency]
        if not applicable:
            continue
        floor = min(rule.floor_price for rule in applicable)
        if amount < floor:
            return GuardResult(passed=False, flag=flag_id, detail=f"{amount} {currency} 低于底价 {floor}")
    return GuardResult(passed=True, flag="", detail="未低于底价")
