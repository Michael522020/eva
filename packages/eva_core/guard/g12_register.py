"""G12 语域。本规则在 P2 增加，不改 G1 到 G11 的判定。"""

from __future__ import annotations

import re

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext

flag_id = "G12_register_mismatch"


def check_register(ctx: GuardContext) -> GuardResult:
    language = ctx.language.lower()
    draft = ctx.draft
    if language.startswith("de"):
        if re.search(r"(?<!\w)du(?!\w)", draft) or re.search(r"(?<!\w)dein\w*", draft, flags=re.IGNORECASE):
            return GuardResult(passed=False, flag=flag_id, detail="德语草稿使用了 du")
        if "Sie" not in draft:
            return GuardResult(passed=False, flag=flag_id, detail="德语草稿缺少 Sie")
    if language.startswith("ja"):
        if not any(token in draft for token in ("ございます", "いただ", "お願い")):
            return GuardResult(passed=False, flag=flag_id, detail="日语草稿缺少敬语")
    if language.startswith("ko"):
        if not any(token in draft for token in ("습니다", "니다")):
            return GuardResult(passed=False, flag=flag_id, detail="韩语草稿缺少敬语终结")
    phrases = ctx.profile.get("avoid_phrases") or []
    if isinstance(phrases, list):
        for phrase in phrases:
            if phrase and str(phrase) in draft:
                return GuardResult(passed=False, flag=flag_id, detail=f"命中忌用表达 {phrase}")
    return GuardResult(passed=True, flag="", detail="语域匹配")
