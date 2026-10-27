"""G3 没有交期来源时不能写具体天数。"""

from __future__ import annotations

import re

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext

flag_id = "G3_lead_time"
DAY_RE = re.compile(r"\b(\d{1,3})\s*(days|day|tage|tagen|dias|días|天)\b", re.IGNORECASE)
REPLACEMENTS = {
    "de": "Der Liefertermin muss mit der Fertigung bestätigt werden.",
    "en": "The lead time must be confirmed with production.",
    "pt-BR": "O prazo precisa ser confirmado com a produção.",
    "es": "El plazo debe confirmarse con producción.",
    "fr": "Le délai doit être confirmé avec la production.",
    "ja": "納期は製造側と確認する必要があります。",
}


def check_lead_time(ctx: GuardContext) -> GuardResult:
    days = [int(match.group(1)) for match in DAY_RE.finditer(ctx.draft)]
    if not days:
        return GuardResult(passed=True, flag="", detail="没有具体天数")
    if ctx.lead_time_days is None or any(day != ctx.lead_time_days for day in days):
        return GuardResult(passed=False, flag=flag_id, detail="具体交期没有数据来源")
    return GuardResult(passed=True, flag="", detail="交期与产品记录一致")


def strip_lead_time(draft: str, language: str) -> str:
    replacement = REPLACEMENTS.get(language, REPLACEMENTS["en"])

    def _swap(match: re.Match[str]) -> str:
        del match
        return replacement

    return DAY_RE.sub(_swap, draft)
