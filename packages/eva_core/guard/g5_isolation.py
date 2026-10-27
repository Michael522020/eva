"""G5 不得出现其他客户的公司名。"""

from __future__ import annotations

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext

flag_id = "G5_customer_isolation"


def check_isolation(ctx: GuardContext) -> GuardResult:
    for name in ctx.other_names:
        if name and name in ctx.draft:
            return GuardResult(passed=False, flag=flag_id, detail=f"草稿含其他客户名称 {name}")
    return GuardResult(passed=True, flag="", detail="没有其他客户信息")
