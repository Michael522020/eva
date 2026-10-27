"""分档路由。任何红线命中都不会自动发送。"""

from __future__ import annotations

from eva_core.config import Settings
from eva_core.contracts.models import Action, CustomerProfile, Intent

ESCALATE_FLAGS = {
    "G1_price_trace",
    "G2_below_floor",
    "G4_cert_claim",
    "G5_customer_isolation",
    "G6_sanctions",
    "G8_bec",
    "G9_injection",
    "G11_uncited_claim",
}


def _is_escalate(flags: list[str]) -> bool:
    return any(flag in ESCALATE_FLAGS for flag in flags)


def route_action(
    *,
    risk_flags: list[str],
    customer: CustomerProfile,
    confidence: float,
    contains_price_or_leadtime: bool,
    intent: Intent,
    settings: Settings,
    kill_switch: bool,
    killed_languages: set[str],
    killed_countries: set[str],
    language: str,
) -> Action:
    if risk_flags:
        action = Action.escalate_human if _is_escalate(risk_flags) else Action.review
    elif customer.flags.sanctions_hit or customer.flags.bec_risk:
        action = Action.escalate_human
    elif customer.tier.value == "D":
        action = Action.reject
    elif customer.is_new and customer.history.inquiry_count < 3:
        action = Action.review
    elif contains_price_or_leadtime:
        action = Action.review
    elif confidence < settings.auto_send_min_confidence:
        action = Action.review
    else:
        action = Action.auto_send

    if action == Action.auto_send and not _whitelist(customer, intent, confidence, language, settings):
        action = Action.review
    if action == Action.auto_send and (
        kill_switch
        or settings.force_auto_send_off()
        or language in killed_languages
        or customer.country_code in killed_countries
    ):
        action = Action.review
    if risk_flags and action == Action.auto_send:
        action = Action.review
    return action


def _whitelist(
    customer: CustomerProfile,
    intent: Intent,
    confidence: float,
    language: str,
    settings: Settings,
) -> bool:
    return (
        customer.history.order_count >= settings.auto_send_min_orders
        and customer.history.inquiry_count >= settings.auto_send_min_inquiries
        and intent.value in settings.whitelist_intents()
        and confidence >= settings.auto_send_whitelist_confidence
        and language in settings.verified_language_set()
        and not customer.is_new
    )
