"""客户匹配：邮箱、域名、公司名三级。匹配不到就建临时档案。"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from difflib import SequenceMatcher

from eva_core.contracts.models import CustomerFlags, CustomerHistory, CustomerProfile, LeadTier, Sender
from eva_core.identity.timezones import language_for_country, timezone_for
from eva_core.ingest.spam import FREE_DOMAINS, domain_of

COMPANY_THRESHOLD = 0.85


@dataclass
class KnownCustomer:
    profile: CustomerProfile
    email: str
    company_name: str | None = None


def _norm(text: str) -> str:
    return "".join(ch.lower() for ch in text if ch.isalnum())


def company_domain(email: str) -> str | None:
    domain = domain_of(email)
    if not domain or domain in FREE_DOMAINS or domain.endswith(".local"):
        return None
    return domain


def match_customer(
    sender: Sender,
    known: list[KnownCustomer],
    *,
    language: str,
    currency_pref: str,
    bec_risk: bool = False,
    blacklist_hit: bool = False,
    sanctions_hit: bool = False,
) -> CustomerProfile:
    email = sender.email.lower()
    for item in known:
        if item.email.lower() == email and email:
            return item.profile
    domain = company_domain(email)
    if domain:
        for item in known:
            if item.profile.domain and item.profile.domain.lower() == domain:
                return item.profile
    if sender.company:
        target = _norm(sender.company)
        best: tuple[float, CustomerProfile] | None = None
        for item in known:
            name = item.company_name or item.profile.company_name or ""
            if not name:
                continue
            score = SequenceMatcher(None, target, _norm(name)).ratio()
            if score >= COMPANY_THRESHOLD and (best is None or score > best[0]):
                best = (score, item.profile)
        if best is not None:
            return best[1]
    digest = hashlib.sha256(email.encode("utf-8")).hexdigest()[:12]
    country = (sender.country_code or "XX").upper()
    return CustomerProfile(
        customer_id=f"temp-{digest}",
        country_code=country,
        tier=LeadTier.C,
        is_new=True,
        language_pref=language or language_for_country(country) or "en",
        timezone=timezone_for(country),
        currency_pref=currency_pref,
        incoterm_pref=None,
        flags=CustomerFlags(
            sanctions_hit=sanctions_hit,
            blacklist_hit=blacklist_hit,
            bec_risk=bec_risk,
        ),
        history=CustomerHistory(),
        company_name=sender.company,
        domain=domain,
        owner_sales=None,
        account_tier=None,
    )
