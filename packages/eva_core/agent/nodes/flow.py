"""状态机节点。每个函数只做一件事。"""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from jinja2 import Environment, FileSystemLoader, select_autoescape

from eva_core.agent.deps import DEPS
from eva_core.agent.nodes.localize import localize
from eva_core.agent.phrasebook import build_draft
from eva_core.agent.route import route_action
from eva_core.contracts.models import (
    Action,
    CustomerProfile,
    InboundMessage,
    Intent,
    LeadTier,
    ReplyDecision,
)
from eva_core.db.repository import GuardEvent
from eva_core.guard.context import GuardContext
from eva_core.guard.g10_promise import strip_promise
from eva_core.guard.g3_lead_time import strip_lead_time
from eva_core.guard.g4_cert import strip_cert_sentences
from eva_core.guard.run_all import failed_flags, run_all
from eva_core.identity.customer_match import match_customer as match_known_customer
from eva_core.identity.lang_detect import count_words, detect_language, resolve_reply_language, secondary_languages
from eva_core.identity.timezones import language_for_country
from eva_core.ingest.normalize import normalize_text
from eva_core.ingest.spam import assess_spam
from eva_core.knowledge.rerank import rerank
from eva_core.knowledge.retrieve import retrieve
from eva_core.logging import get_logger
from eva_core.security.sanitize import safe_display_name

log = get_logger("eva.agent")
UTC = ZoneInfo("UTC")
# few-shot 池取用上限。池子可能很大，但检索只需要少量样例，
# 一次全量拉出来会让"落库"变成"换个地方全量加载"（契约 R-02）。
FEW_SHOT_POOL_LIMIT = 200
INTENT_RULES: list[tuple[Intent, tuple[str, ...]]] = [
    (Intent.complaint, ("complaint", "beschwerde", "reclama", "投诉")),
    (Intent.price, ("price", "preis", "preço", "precio", "prix", "报价", "单价", "quote", "angebot")),
    (Intent.sample, ("sample", "muster", "amostra", "muestra", "样品")),
    (Intent.leadtime, ("lead time", "lieferzeit", "prazo", "plazo", "交期")),
    (Intent.moq, ("moq", "mindest", "起订")),
    (Intent.spec, ("specification", "datasheet", "规格", "参数")),
    (Intent.payment, ("payment", "pagamento", "zahlung", "付款")),
    (Intent.shipping, ("shipping", "freight", "物流")),
    (Intent.partnership, ("agent", "distributor", "代理")),
]


def normalize(state: dict[str, object]) -> dict[str, object]:
    message = state["message"]
    assert isinstance(message, InboundMessage)
    text = normalize_text(message.body_text, message.body_html)
    updated = message.model_copy(update={"body_text": text})
    return {"message": updated}


def classify_intent(state: dict[str, object]) -> dict[str, object]:
    message = _message(state)
    lowered = message.body_text.lower()
    guess = Intent.non_business
    for intent, words in INTENT_RULES:
        if any(word in lowered for word in words):
            guess = intent
            break
    deps = DEPS.get()
    degraded: list[str] = []
    try:
        result = deps.llm.complete_json(
            task="classify_intent",
            payload={"intent_guess": guess.value, "message_id": message.message_id},
        )
        intent = Intent(str(result["intent"]))
    except Exception as exc:
        # 模型超时、超报或返回非法结构都不能让整条链路崩。
        # 退回规则判定并打降级标记，降级件一律转人工，不自动发送。
        log.warning("意图分类降级为规则判定", error=type(exc).__name__)
        intent = guess
        degraded.append("degraded:intent_classify")
    return {"intent": intent, "degraded": degraded}


def score_lead(state: dict[str, object]) -> dict[str, object]:
    message = _message(state)
    text = message.body_text
    reasons: list[str] = []
    has_sku = re.search(r"\bEVA-SYN-[A-Z0-9]+\b", text) is not None
    has_qty = re.search(r"\b\d{2,6}\s*(pcs|pieces|stück|stueck|peças|pecas|件)?\b", text, flags=re.IGNORECASE) is not None
    has_lead = re.search(r"\b\d{1,3}\s*(days|tage|tagen|dias|días|天)\b", text, flags=re.IGNORECASE) is not None
    spam = state.get("spam_d", False)
    if spam:
        reasons.append("反垃圾规则判为 D")
        tier = LeadTier.D
    elif has_sku and has_qty and has_lead:
        if has_sku:
            reasons.append("正文写明型号")
        if has_qty:
            reasons.append("正文写明数量")
        if has_lead:
            reasons.append("正文写明交期天数")
        tier = LeadTier.A
    elif has_sku or has_qty:
        reasons.append("有需求但规格、数量或交期不完整")
        tier = LeadTier.B
    else:
        reasons.append("没有型号、数量和交期，按泛询处理")
        tier = LeadTier.C
    if not reasons:
        reasons.append("没有可核对依据，不定为 A")
        tier = LeadTier.C
    return {"tier": tier, "score_reasons": reasons}


def match_customer(state: dict[str, object]) -> dict[str, object]:
    deps = DEPS.get()
    message = _message(state)
    country = message.sender.country_code
    detected, confidence = detect_language(message.body_text, country)
    language, update_pref = resolve_reply_language(
        language_pref=None,
        detected_language=detected,
        detected_confidence=confidence,
        word_count=count_words(message.body_text),
        country_code=country,
    )
    del update_pref
    profile_currency = "USD"
    if country and country.upper() in deps.profiles:
        profile_currency = str(deps.profiles[country.upper()].get("currency") or "USD")
    sanctions_hit = bool(country and country.upper() in set(deps.sanctions.get("countries", [])))
    customer = match_known_customer(
        message.sender,
        deps.repo.list_customers(),
        language=language,
        currency_pref=profile_currency,
        bec_risk=bool(state.get("bec_risk", False)),
        blacklist_hit=bool(state.get("blacklist_hit", False)),
        sanctions_hit=sanctions_hit,
    )
    customer = customer.model_copy(update={"tier": state["tier"]})
    secondaries = secondary_languages(message.body_text, language)
    message = message.model_copy(update={"detected_language": detected, "secondary_languages": secondaries})
    return {"customer": customer, "language": language, "message": message}


def retrieve_node(state: dict[str, object]) -> dict[str, object]:
    deps = DEPS.get()
    message = _message(state)
    customer = _customer(state)
    found = retrieve(
        deps.bundle,
        text=message.body_text,
        form=message.source_form_fields,
        customer=customer,
        intent=state["intent"],
        kb_replies=deps.repo.list_kb_replies(),
    )
    pool = [
        str(item["draft_final"])
        for item in deps.repo.list_few_shot_pool(limit=FEW_SHOT_POOL_LIMIT)
        if item.get("language") == state["language"] and item.get("intent") == state["intent"].value
    ]
    if pool:
        found.few_shot = pool[:3] + found.few_shot
        found.few_shot_note = ""
    elif not found.few_shot:
        found.few_shot_note = f"few_shot_missing:{state['language']}"
    citations = rerank(message.body_text, found.citations)
    found.citations = citations
    try:
        # 这一步的返回值当前没有参与决策（排序仍由规则完成），
        # 模型不可用时保持规则排序即可，不因此判定整条链路降级。
        deps.llm.complete_json(task="rerank", payload={"ids": [item.source_id for item in citations]})
    except Exception as exc:
        log.warning("重排模型调用失败，沿用规则排序", error=type(exc).__name__)
    return {"retrieval": found}


def plan(state: dict[str, object]) -> dict[str, object]:
    found = state["retrieval"]
    points: list[str] = []
    if found.unit_price:
        points.append("单价")
    else:
        points.append("价格缺失")
    if found.moq is not None:
        points.append("MOQ")
    if found.lead_time_days is not None:
        points.append("交期记录")
    if found.certs:
        points.append("有效认证")
    if found.specs:
        points.append("规格")
    questions: list[str] = []
    if "incoterm_not_specified" in found.missing_info:
        questions.append("贸易术语")
    if "port" not in _message(state).body_text.lower() and "hafen" not in _message(state).body_text.lower() and "porto" not in _message(state).body_text.lower():
        questions.append("目的港")
    return {"answer_points": points, "questions": questions[:2]}


def draft(state: dict[str, object]) -> dict[str, object]:
    deps = DEPS.get()
    message = _message(state)
    customer = _customer(state)
    found = state["retrieval"]
    language = str(state["language"])
    profile = deps.profiles.get(customer.country_code, {})
    slots = {
        "sku": found.sku or "unknown",
        "unit_price": found.unit_price,
        "currency": found.currency,
        "incoterm": found.incoterm,
        "moq": found.moq,
        "lead_time_days": found.lead_time_days,
        "packaging": found.packaging,
        "hs_code": found.hs_code,
        "specs": found.specs,
        "certs": found.certs,
        # 买家姓名是客户可控字段，净化后才允许进草稿
        "given_name": safe_display_name(message.sender.name),
    }
    env = Environment(
        loader=FileSystemLoader(str(_prompt_dir())),
        autoescape=select_autoescape(disabled_extensions=("j2",)),
    )
    template = env.get_template("draft.j2")
    rendered = template.render(
        language=language,
        style=profile.get("style", ""),
        must_include=profile.get("must_include", []),
        avoid=profile.get("avoid", []),
        price_talk=profile.get("price_talk", ""),
        few_shot=found.few_shot,
        facts=slots,
        customer_message=message.body_text,
    )
    del rendered
    text = build_draft(language, message.channel.value, slots)
    note = found.few_shot_note or "few_shot_used"
    return {"draft_text": text, "draft_note": note, "slots": slots, "prompt_rendered": True}


def localize_node(state: dict[str, object]) -> dict[str, object]:
    deps = DEPS.get()
    message = _message(state)
    customer = _customer(state)
    profile = deps.profiles.get(customer.country_code, {})
    degraded: list[str] = []
    try:
        now = deps.clock()
    except Exception as exc:
        # 时钟不可用时退回系统时间，并打降级标记，避免整条链路崩掉
        log.warning("时钟不可用，退回系统时间", error=type(exc).__name__)
        now = datetime.now(UTC)
        degraded.append("degraded:clock")
    text, draft_html, trace, extra_missing = localize(
        str(state["draft_text"]),
        language=str(state["language"]),
        country_code=customer.country_code,
        profile=profile,
        glossary=deps.bundle.glossary,
        sender_name=message.sender.name,
        timezone_name=customer.timezone,
        now=now,
        channel=message.channel.value,
        slots=state["slots"],
        customer_message=message.body_text,
    )
    return {
        "draft_text": text,
        "draft_html": draft_html,
        "localize_trace": trace,
        "extra_missing": extra_missing,
        "degraded": degraded,
    }


def guard_node(state: dict[str, object]) -> dict[str, object]:
    flags, draft, draft_html = _guard_once(state, str(state["draft_text"]))
    if any(flag in {"G1_price_trace", "G7_language"} for flag in flags):
        flags, draft, draft_html = _guard_once(state, draft)
    # 降级标记并进红线命中：降级件一律转人工，不允许自动发送
    for item in state.get("degraded") or []:
        if item not in flags:
            flags.append(str(item))
    return {"risk_flags": flags, "draft_text": draft, "draft_html": draft_html}


def route(state: dict[str, object]) -> dict[str, object]:
    deps = DEPS.get()
    customer = _customer(state)
    found = state["retrieval"]
    contains = bool(found.unit_price) or bool(found.lead_time_days and re.search(r"\d", str(state["draft_text"])))
    confidence = (
        deps.settings.confidence_grounded_tier_a
        if found.unit_price and state["tier"] == LeadTier.A
        else deps.settings.confidence_ungrounded
    )
    action = route_action(
        risk_flags=list(state["risk_flags"]),
        customer=customer,
        confidence=confidence,
        contains_price_or_leadtime=contains,
        intent=state["intent"],
        settings=deps.settings,
        kill_switch=deps.kill_switch.global_off,
        killed_languages=deps.kill_switch.languages,
        killed_countries=deps.kill_switch.countries,
        language=str(state["language"]),
    )
    if action == Action.auto_send and state["risk_flags"]:
        action = Action.review
    return {"action": action, "confidence": confidence}


def persist(state: dict[str, object]) -> dict[str, object]:
    deps = DEPS.get()
    message = _message(state)
    found = state["retrieval"]
    missing = list(found.missing_info) + list(state.get("extra_missing") or [])
    reason_bits = list(state["score_reasons"])
    if state.get("draft_note"):
        reason_bits.append(str(state["draft_note"]))
    decision = ReplyDecision(
        message_id=message.message_id,
        action=state["action"],
        language=str(state["language"]),
        draft_text=str(state["draft_text"]),
        confidence=float(state["confidence"]),
        reason="；".join(reason_bits),
        citations=found.citations,
        missing_info=missing,
        risk_flags=list(state["risk_flags"]),
        intent=state["intent"],
        tier=state["tier"],
        score_reasons=list(state["score_reasons"]),
        localize_trace=list(state.get("localize_trace") or []),
        prompt_version=deps.settings.prompt_version,
        model_name=deps.settings.draft_model if deps.llm.uses_network else "stub",
        draft_html=state.get("draft_html"),
        synthetic=message.synthetic or deps.bundle.synthetic,
    )
    # 询盘、决策、红线事件一次写入（契约 R-03 / P-03）。
    # 内存实现用同一把锁保证中间态不可见；
    # Postgres 实现放进同一事务，失败整体回滚，不会留下"有决策没红线"的审计缺口。
    guard_events = [
        GuardEvent(
            message_id=message.message_id,
            flag=flag,
            detail=flag,
            prompt_version=decision.prompt_version,
            model=decision.model_name,
            created_at=datetime.now(UTC),
        )
        for flag in decision.risk_flags
    ]
    deps.repo.persist_decision(
        message_payload=message.model_dump(mode="json"),
        decision=decision,
        guard_events=guard_events,
    )
    return {"decision": decision}


def _guard_once(state: dict[str, object], draft: str) -> tuple[list[str], str, str | None]:
    deps = DEPS.get()
    customer = _customer(state)
    message = _message(state)
    found = state["retrieval"]
    quotes = {rule.id: rule for rule in deps.bundle.quotes}
    ctx = GuardContext(
        draft=draft,
        language=str(state["language"]),
        message_text=_message(state).body_text,
        citations=found.citations,
        quotes_by_id=quotes,
        cert_names_valid={item["name"] for item in found.certs},
        sku=found.sku,
        lead_time_days=found.lead_time_days,
        customer=customer,
        other_names=[
            item.company_name or ""
            for item in deps.repo.list_customers()
            if item.company_name != customer.company_name
        ],
        profile=deps.profiles.get(customer.country_code, {}),
        sanctions_countries=set(deps.sanctions.get("countries", [])),
        hs_code=found.hs_code,
        dual_use_prefixes=list(deps.sanctions.get("dual_use_hs_prefixes", [])),
        # 客户可控字段一并送进红线，姓名和公司名里藏指令同样要拦
        customer_fields=[
            message.sender.name,
            message.sender.company or "",
            message.subject or "",
        ],
    )
    results = run_all(ctx)
    flags = failed_flags(results)
    if "G3_lead_time" in flags:
        draft = strip_lead_time(draft, str(state["language"]))
    if "G4_cert_claim" in flags:
        missing = [name for name in ("CE", "RoHS", "FCC") if name not in ctx.cert_names_valid and name in draft]
        draft = strip_cert_sentences(draft, missing or ["CE"])
    if "G10_overpromise" in flags:
        draft = strip_promise(draft)
    return flags, draft, state.get("draft_html") if isinstance(state.get("draft_html"), str) else None


def _message(state: dict[str, object]) -> InboundMessage:
    message = state["message"]
    assert isinstance(message, InboundMessage)
    return message


def _customer(state: dict[str, object]) -> CustomerProfile:
    customer = state["customer"]
    assert isinstance(customer, CustomerProfile)
    return customer


def _prompt_dir():
    from pathlib import Path

    return Path(__file__).resolve().parents[1] / "prompts"


def language_or_country(country: str | None) -> str:
    return language_for_country(country) or "en"
