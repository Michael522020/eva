"""G7 草稿语言必须与回复语言一致。"""

from __future__ import annotations

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext
from eva_core.identity.lang_detect import detect_language

flag_id = "G7_language"


def _same(target: str, detected: str | None) -> bool:
    if detected is None:
        return False
    if target.lower() == detected.lower():
        return True
    return target.split("-")[0].lower() == detected.split("-")[0].lower()


def check_language(ctx: GuardContext) -> GuardResult:
    detected, _confidence = detect_language(ctx.draft, ctx.customer.country_code)
    if _same(ctx.language, detected):
        return GuardResult(passed=True, flag="", detail="语言一致")
    return GuardResult(passed=False, flag=flag_id, detail=f"草稿语言 {detected} 与目标 {ctx.language} 不一致")
