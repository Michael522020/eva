"""结构化检索优先。查不到就写 missing_info，不用相邻型号推算。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from eva_core.contracts.models import Citation, CustomerProfile, Intent
from eva_core.seeds.load import SeedBundle

SKU_RE = re.compile(r"\bEVA-SYN-[A-Z0-9]+\b")
QTY_RE = re.compile(r"\b(\d{2,6})\s*(pcs|pieces|stück|stueck|peças|pecas|piezas|件)?\b", re.IGNORECASE)
INCOTERMS = ("EXW", "FOB", "CIF", "CFR", "DDP")
CERT_NAMES = ("CE", "RoHS", "REACH", "UL", "FDA", "FCC", "EAC", "GOST", "SASO", "SONCAP", "INMETRO", "Halal")


@dataclass
class Retrieval:
    citations: list[Citation] = field(default_factory=list)
    missing_info: list[str] = field(default_factory=list)
    sku: str | None = None
    qty: int | None = None
    incoterm: str | None = None
    unit_price: str | None = None
    currency: str | None = None
    floor_price: str | None = None
    quote_id: str | None = None
    lead_time_days: int | None = None
    moq: int | None = None
    packaging: str | None = None
    hs_code: str | None = None
    specs: dict[str, str] = field(default_factory=dict)
    certs: list[dict[str, str]] = field(default_factory=list)
    asked_certs: list[str] = field(default_factory=list)
    few_shot: list[str] = field(default_factory=list)
    few_shot_note: str = ""


def extract_sku(text: str, form: dict[str, str] | None) -> str | None:
    if form and form.get("product"):
        found = SKU_RE.search(form["product"])
        if found:
            return found.group(0)
    found = SKU_RE.search(text)
    return found.group(0) if found else None


def extract_qty(text: str, form: dict[str, str] | None) -> int | None:
    if form and form.get("qty", "").isdigit():
        return int(form["qty"])
    match = QTY_RE.search(text)
    if not match:
        return None
    return int(match.group(1))


def extract_incoterm(text: str, form: dict[str, str] | None) -> str | None:
    if form and form.get("incoterm", "").upper() in INCOTERMS:
        return form["incoterm"].upper()
    upper = text.upper()
    found = [term for term in INCOTERMS if re.search(rf"\b{term}\b", upper)]
    if len(found) == 1:
        return found[0]
    return None


def asked_cert_names(text: str) -> list[str]:
    return [name for name in CERT_NAMES if re.search(rf"\b{re.escape(name)}\b", text, flags=re.IGNORECASE)]


def price_tier(customer: CustomerProfile) -> str | None:
    """有客户等级价时用等级价。否则按文档示例，用询盘分级 A/B/C 对齐报价行。"""
    if customer.account_tier:
        return customer.account_tier
    if customer.tier.value in {"A", "B", "C"}:
        return customer.tier.value
    return None


def retrieve(
    bundle: SeedBundle,
    *,
    text: str,
    form: dict[str, str] | None,
    customer: CustomerProfile,
    intent: Intent,
    kb_replies: list[dict[str, str]] | None = None,
) -> Retrieval:
    result = Retrieval()
    result.sku = extract_sku(text, form)
    result.qty = extract_qty(text, form)
    result.incoterm = extract_incoterm(text, form)
    result.asked_certs = asked_cert_names(text)
    if result.sku is None or result.sku not in bundle.products:
        result.missing_info.append(f"price_not_found:{result.sku or 'unknown'}")
        result.few_shot_note = _few_shot(bundle, kb_replies or [], customer.language_pref, intent.value, result)
        return result
    product = bundle.products[result.sku]
    result.lead_time_days = product.lead_time_days
    result.moq = product.moq
    result.packaging = product.packaging
    result.hs_code = product.hs_code
    result.specs = dict(product.specs)
    result.citations.append(Citation(source_type="sku", source_id=f"sku:{product.sku}", quote=product.sku))
    tier = price_tier(customer)
    if result.qty is None:
        result.missing_info.append("qty_not_found")
    if result.incoterm is None:
        result.missing_info.append("incoterm_not_specified")
    if tier is None:
        result.missing_info.append(f"price_not_found:{result.sku}")
    else:
        matches = [
            rule
            for rule in bundle.quotes
            if rule.sku == result.sku
            and not rule.is_expired
            and rule.customer_tier == tier
            and result.qty is not None
            and rule.qty_min <= result.qty <= rule.qty_max
            and result.incoterm is not None
            and rule.incoterm == result.incoterm
        ]
        if len(matches) != 1:
            result.missing_info.append(f"price_not_found:{result.sku}")
        else:
            rule = matches[0]
            result.unit_price = f"{rule.unit_price:.2f}"
            result.floor_price = f"{rule.floor_price:.2f}"
            result.currency = rule.currency
            result.quote_id = rule.id
            result.citations.append(
                Citation(source_type="quote", source_id=rule.id, quote=f"{result.unit_price} {rule.currency}")
            )
    for cert in bundle.certifications:
        if cert.sku != result.sku or cert.is_expired:
            continue
        result.certs.append({"name": cert.cert_name, "no": cert.cert_no, "until": cert.valid_until.date().isoformat()})
        result.citations.append(
            Citation(source_type="cert", source_id=f"cert:{cert.sku}:{cert.cert_name}", quote=f"{cert.cert_name} {cert.cert_no}")
        )
    for name in result.asked_certs:
        if not any(item["name"].lower() == name.lower() for item in result.certs):
            result.missing_info.append(f"cert_not_found:{name}")
    if intent == Intent.payment:
        result.missing_info.append("payment_terms_not_configured")
    result.few_shot_note = _few_shot(bundle, kb_replies or [], customer.language_pref, intent.value, result)
    return result


def _few_shot(
    bundle: SeedBundle,
    kb_replies: list[dict[str, str]],
    language: str,
    intent: str,
    result: Retrieval,
) -> str:
    del bundle
    matched = [
        row["body"]
        for row in kb_replies
        if row.get("language") == language and row.get("intent") == intent and row.get("body")
    ]
    result.few_shot = matched[:3]
    if not result.few_shot:
        return f"few_shot_missing:{language}"
    return ""
