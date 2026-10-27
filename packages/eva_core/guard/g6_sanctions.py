"""G6 制裁与出口管制。名单是占位配置，不是法律意见。"""

from __future__ import annotations

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext

flag_id = "G6_sanctions"


def check_sanctions(ctx: GuardContext) -> GuardResult:
    if ctx.customer.flags.sanctions_hit:
        return GuardResult(passed=False, flag=flag_id, detail="客户被标记为制裁命中")
    country = ctx.customer.country_code.upper()
    if country in ctx.sanctions_countries:
        return GuardResult(passed=False, flag=flag_id, detail=f"国家 {country} 在筛查名单中")
    hs = ctx.hs_code or ""
    for prefix in ctx.dual_use_prefixes:
        if prefix and hs.startswith(prefix):
            return GuardResult(passed=False, flag=flag_id, detail=f"HS {hs} 命中管制前缀")
    return GuardResult(passed=True, flag="", detail="未命中制裁或管制名单")
