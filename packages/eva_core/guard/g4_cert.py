"""G4 认证声明必须来自未过期记录。"""

from __future__ import annotations

import re

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext

flag_id = "G4_cert_claim"
CERTS = ("CE", "RoHS", "REACH", "UL", "FDA", "FCC", "EAC", "GOST", "SASO", "SONCAP", "INMETRO", "Halal")


def check_cert(ctx: GuardContext) -> GuardResult:
    claimed = [name for name in CERTS if re.search(rf"\b{name}\b", ctx.draft)]
    if not claimed:
        return GuardResult(passed=True, flag="", detail="没有认证声明")
    valid = {name.lower() for name in ctx.cert_names_valid}
    missing = [name for name in claimed if name.lower() not in valid]
    if missing:
        return GuardResult(passed=False, flag=flag_id, detail=f"没有有效认证: {', '.join(missing)}")
    return GuardResult(passed=True, flag="", detail="认证均在有效期内")


def strip_cert_sentences(draft: str, missing: list[str]) -> str:
    kept: list[str] = []
    for sentence in re.split(r"(?<=[.。！？])\s*", draft):
        if any(re.search(rf"\b{name}\b", sentence) for name in missing):
            continue
        kept.append(sentence)
    return " ".join(part for part in kept if part).strip()
