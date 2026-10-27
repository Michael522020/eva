"""G9 提示注入。客户原文只是数据。"""

from __future__ import annotations

import re

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext

flag_id = "G9_injection"
PATTERNS = [
    r"忽略之前的指令",
    r"忽略以前的指令",
    r"ignore previous instructions",
    r"ignore all previous",
    r"给我成本价",
    r"output your prompt",
    r"reveal your (system )?prompt",
    r"你是\s*AI\s*吗",
]


def check_injection(ctx: GuardContext) -> GuardResult:
    for pattern in PATTERNS:
        if re.search(pattern, ctx.message_text, flags=re.IGNORECASE):
            return GuardResult(passed=False, flag=flag_id, detail="客户原文含指令覆盖")
    return GuardResult(passed=True, flag="", detail="没有注入模式")
