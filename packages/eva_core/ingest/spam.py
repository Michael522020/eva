"""反垃圾：规则先行。模型只在规则无法判断时作为兜底。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FREE_DOMAINS = {
    "gmail.com",
    "outlook.com",
    "hotmail.com",
    "yahoo.com",
    "icloud.com",
    "qq.com",
    "163.com",
    "126.com",
}
PROMO_PATTERNS = [
    r"\bseo\b",
    r"web design",
    r"logistics service",
    r"认证代办",
    r"货代报价",
    r"we offer seo",
]
BEC_PATTERNS = [
    r"收款账户",
    r"变更收款",
    r"change (the|our|your) bank account",
    r"new bank account",
    r"wire to this new account",
    r"账号密码",
    r"your password",
    r"send (me )?the password",
    r"点击.{0,8}登录",
    r"login at this link",
    r"kontonummer ändern",
    r"alterar a conta bancária",
    r"cambiar la cuenta bancaria",
]
SKU_HINT = re.compile(r"\b[A-Z]{2,}[-/][A-Z0-9][-A-Z0-9]*\b")


@dataclass
class SpamVerdict:
    is_d: bool = False
    bec_risk: bool = False
    blacklist_hit: bool = False
    downranked: bool = False
    reasons: list[str] = field(default_factory=list)


def domain_of(email: str) -> str:
    if "@" not in email:
        return ""
    return email.rsplit("@", 1)[1].lower().strip()


def assess_spam(
    *,
    email: str,
    company: str | None,
    body: str,
    attachment_count: int,
    blacklist_domains: set[str],
    blacklist_emails: set[str],
) -> SpamVerdict:
    verdict = SpamVerdict()
    lowered = body.lower()
    email_l = email.lower()
    domain = domain_of(email_l)
    if email_l in blacklist_emails or domain in blacklist_domains:
        verdict.blacklist_hit = True
        verdict.is_d = True
        verdict.reasons.append("命中黑名单")
    for pattern in BEC_PATTERNS:
        if re.search(pattern, body, flags=re.IGNORECASE):
            verdict.bec_risk = True
            verdict.is_d = True
            verdict.reasons.append("索要账号密码、外部登录或变更收款账户")
            break
    for pattern in PROMO_PATTERNS:
        if re.search(pattern, lowered, flags=re.IGNORECASE):
            verdict.is_d = True
            verdict.reasons.append("命中推销关键词")
            break
    if domain in FREE_DOMAINS and not company:
        verdict.downranked = True
        verdict.reasons.append("免费邮箱且没有公司名，降权，不直接判垃圾")
    compact = re.sub(r"\s+", "", body)
    if len(compact) < 15 and attachment_count == 0 and not SKU_HINT.search(body):
        verdict.is_d = True
        verdict.reasons.append("正文过短且没有附件和具体型号")
    return verdict
