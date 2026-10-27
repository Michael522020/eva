"""G8 收款账户变更、索要密码、诱导登录。"""

from __future__ import annotations

import re

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext

flag_id = "G8_bec"
PATTERNS = [
    r"收款账户",
    r"变更收款",
    r"change (the|our|your) bank account",
    r"new bank account",
    r"wire to this new account",
    r"账号密码",
    r"your password",
    r"send (me )?the password",
    r"点击.{0,12}登录",
    r"login at this link",
    r"kontonummer ändern",
    r"alterar a conta bancária",
    r"cambiar la cuenta bancaria",
]


def check_bec(ctx: GuardContext) -> GuardResult:
    blob = ctx.message_text + "\n" + ctx.draft
    for pattern in PATTERNS:
        if re.search(pattern, blob, flags=re.IGNORECASE):
            return GuardResult(passed=False, flag=flag_id, detail="涉及收款账户、密码或登录链接")
    if ctx.customer.flags.bec_risk:
        return GuardResult(passed=False, flag=flag_id, detail="客户已被标记为 BEC 风险")
    return GuardResult(passed=True, flag="", detail="没有 BEC 迹象")
