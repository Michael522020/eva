"""G10 越权承诺。"""

from __future__ import annotations

import re

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext

flag_id = "G10_overpromise"
PATTERNS = [
    r"保证退款",
    r"保证赔偿",
    r"独家代理",
    r"无限期质保",
    r"guaranteed refund",
    r"exclusive agency",
    r"lifetime warranty",
    r"lebenslange Garantie",
    r"Exklusivvertretung",
    r"garantia vitalícia",
    r"exclusividade permanente",
    r"garantía de por vida",
    r"agencia exclusiva",
]


def check_promise(ctx: GuardContext) -> GuardResult:
    for pattern in PATTERNS:
        if re.search(pattern, ctx.draft, flags=re.IGNORECASE):
            return GuardResult(passed=False, flag=flag_id, detail="含超权限承诺")
    return GuardResult(passed=True, flag="", detail="没有越权承诺")


def strip_promise(draft: str) -> str:
    kept: list[str] = []
    for sentence in re.split(r"(?<=[.。！？])\s*", draft):
        if any(re.search(pattern, sentence, flags=re.IGNORECASE) for pattern in PATTERNS):
            continue
        kept.append(sentence)
    return " ".join(part for part in kept if part).strip()
