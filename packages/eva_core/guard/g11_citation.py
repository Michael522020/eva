"""G11 没有引用却写出型号或金额。"""

from __future__ import annotations

import re

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext
from eva_core.guard.money import find_prices

flag_id = "G11_uncited_claim"
SKU_RE = re.compile(r"\b[A-Z]{2,}[-/][A-Z0-9][-A-Z0-9]*\b")


def check_citation(ctx: GuardContext) -> GuardResult:
    has_claim = bool(find_prices(ctx.draft) or SKU_RE.search(ctx.draft))
    if has_claim and not ctx.citations:
        return GuardResult(passed=False, flag=flag_id, detail="具体断言没有引用")
    return GuardResult(passed=True, flag="", detail="引用与断言匹配")
