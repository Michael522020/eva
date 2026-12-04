"""八步本地化。全部是确定性代码，不调用模型，不做货币换算。"""

from __future__ import annotations

import html
import re
import unicodedata
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from eva_core.agent.phrasebook import expansion_lines
from eva_core.contracts.models import GlossaryEntry
from eva_core.security.sanitize import safe_display_name

Trace = list[dict[str, str]]
INCH_MM = Decimal("25.4")
LB_KG = Decimal("0.45359237")
GAL_L = Decimal("3.785411784")
SQFT_M2 = Decimal("0.09290304")

INCH_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(inch|inches|in)\b", re.IGNORECASE)
MM_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*mm\b", re.IGNORECASE)
LB_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(lb|lbs|pounds)\b", re.IGNORECASE)
KG_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*kg\b", re.IGNORECASE)
GAL_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(gal|gallons)\b", re.IGNORECASE)
SQFT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(sq ft|sqft)\b", re.IGNORECASE)
F_RE = re.compile(r"\b(-?\d+(?:\.\d+)?)\s*°?\s*F\b")
DATE_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
LOCAL_CURRENCY_ASK = re.compile(
    r"(换成|折算|in\s+(EUR|BRL|CNY|GBP)|em\s+reais|en\s+euros)",
    re.IGNORECASE,
)


def localize(
    draft: str,
    *,
    language: str,
    country_code: str,
    profile: dict[str, object],
    glossary: list[GlossaryEntry],
    sender_name: str,
    timezone_name: str,
    now: datetime,
    channel: str,
    slots: dict[str, object],
    customer_message: str,
) -> tuple[str, str | None, Trace, list[str]]:
    trace: Trace = []
    missing: list[str] = []
    text = draft
    text = _lock_terms(text, glossary, language, country_code, trace)
    text = _units(text, str(profile.get("units") or "metric"), trace)
    if LOCAL_CURRENCY_ASK.search(customer_message):
        missing.append("currency_conversion_refused")
        trace.append({"step": "currency", "detail": "客户要求本币，不换算"})
    else:
        trace.append({"step": "currency", "detail": "保持报价币种"})
    text = _dates(text, language, trace)
    text = _address(text, str(profile.get("address_form") or ""), sender_name, bool(profile.get("family_name_first")), trace)
    text = _greeting(text, language, timezone_name, now, bool(profile.get("greeting_by_time", True)), trace)
    text = _holiday(text, profile, now, trace)
    if language.startswith("tr"):
        replaced = text.replace("Istanbul", "İstanbul")
        if replaced != text:
            trace.append({"step": "turkish_i", "detail": "Istanbul → İstanbul"})
        text = replaced
    text = unicodedata.normalize("NFC", text)
    trace.append({"step": "nfc", "detail": "NFC"})
    text = _length(text, language, channel, slots, trace)
    draft_html = None
    if profile.get("rtl"):
        draft_html = f'<div dir="rtl">{html.escape(text)}</div>'
        trace.append({"step": "rtl", "detail": "dir=rtl"})
    return text, draft_html, trace, missing


def count_words(text: str, language: str) -> int:
    base = language.split("-")[0]
    if base in {"ja", "zh", "ko", "th"}:
        chars = re.sub(r"[\s，。、！？,.!?;；：「」\"'()（）\[\]【】]+", "", text)
        return max(1, round(len(chars) / 2))
    return len(re.findall(r"\w+", text, flags=re.UNICODE))


def length_bounds(language: str, channel: str) -> tuple[int, int]:
    if channel == "whatsapp":
        return (1, 80)
    base = language.split("-")[0]
    if base in {"de", "ja"}:
        return (200, 280)
    if base in {"en", "es"}:
        return (150, 220)
    return (1, 500)


def _lock_terms(
    text: str,
    glossary: list[GlossaryEntry],
    language: str,
    country_code: str,
    trace: Trace,
) -> str:
    protected: dict[str, str] = {}
    for index, entry in enumerate(glossary):
        if not entry.do_not_translate or entry.term not in text:
            continue
        token = f"@@T{index}@@"
        text = text.replace(entry.term, token)
        protected[token] = entry.term
        trace.append({"step": "term_lock", "detail": entry.term})
    lang_keys = [f"{language}-{country_code}", language, language.split("-")[0]]
    if country_code == "MX" and language.startswith("es"):
        lang_keys.insert(0, "es-MX")
    if country_code == "ES" and language.startswith("es"):
        lang_keys.insert(0, "es")
    for entry in glossary:
        if entry.do_not_translate:
            continue
        target = next((entry.translations[key] for key in lang_keys if key in entry.translations), "")
        source = entry.translations.get("en") or entry.term
        if not target or target == source:
            continue
        pattern = re.compile(rf"(?<!\w){re.escape(source)}(?!\w)")
        if pattern.search(text):
            text = pattern.sub(target, text)
            trace.append({"step": "term_translate", "detail": f"{source}->{target}"})
    for token, term in protected.items():
        text = text.replace(token, term)
    return text


def _fmt(value: Decimal) -> str:
    quantized = value.quantize(Decimal("0.001"))
    text = format(quantized, "f").rstrip("0").rstrip(".")
    return text


def _units(text: str, system: str, trace: Trace) -> str:
    def inch_to_mm(match: re.Match[str]) -> str:
        mm = Decimal(match.group(1)) * INCH_MM
        trace.append({"step": "unit", "detail": f"{match.group(0)} -> {_fmt(mm)} mm"})
        return f"{_fmt(mm)} mm"

    def mm_to_inch(match: re.Match[str]) -> str:
        inches = (Decimal(match.group(1)) / INCH_MM).quantize(Decimal("0.01"))
        trace.append({"step": "unit", "detail": f"{match.group(0)} -> {inches} inch"})
        return f"{inches} inch"

    def lb_to_kg(match: re.Match[str]) -> str:
        kg = (Decimal(match.group(1)) * LB_KG).quantize(Decimal("0.001"))
        trace.append({"step": "unit", "detail": f"{match.group(0)} -> {kg} kg"})
        return f"{kg} kg"

    def gal_to_l(match: re.Match[str]) -> str:
        liters = (Decimal(match.group(1)) * GAL_L).quantize(Decimal("0.001"))
        trace.append({"step": "unit", "detail": f"{match.group(0)} -> {liters} L"})
        return f"{liters} L"

    def sqft_to_m2(match: re.Match[str]) -> str:
        area = (Decimal(match.group(1)) * SQFT_M2).quantize(Decimal("0.001"))
        trace.append({"step": "unit", "detail": f"{match.group(0)} -> {area} m2"})
        return f"{area} m2"

    def f_to_c(match: re.Match[str]) -> str:
        celsius = ((Decimal(match.group(1)) - Decimal(32)) * Decimal(5) / Decimal(9)).quantize(Decimal("0.1"))
        trace.append({"step": "unit", "detail": f"{match.group(0)} -> {celsius} C"})
        return f"{celsius} C"

    if system == "metric":
        text = INCH_RE.sub(inch_to_mm, text)
        text = LB_RE.sub(lb_to_kg, text)
        text = GAL_RE.sub(gal_to_l, text)
        text = SQFT_RE.sub(sqft_to_m2, text)
        text = F_RE.sub(f_to_c, text)
    elif system == "imperial":
        text = MM_RE.sub(mm_to_inch, text)
    return text


def _dates(text: str, language: str, trace: Trace) -> str:
    def repl(match: re.Match[str]) -> str:
        year, month, day = match.group(1), match.group(2), match.group(3)
        if language.startswith("de"):
            formatted = f"{day}.{month}.{year}"
        elif language.startswith("en") and False:
            formatted = match.group(0)
        elif language == "en-US" or language == "en":
            formatted = f"{month}/{day}/{year}"
        elif language.startswith("ja"):
            formatted = f"{year}年{int(month)}月{int(day)}日"
        else:
            formatted = f"{day}/{month}/{year}"
        trace.append({"step": "date", "detail": f"{match.group(0)} -> {formatted}"})
        return formatted

    return DATE_RE.sub(repl, text)


def _address(text: str, address_form: str, sender_name: str, family_first: bool, trace: Trace) -> str:
    # 买家姓名是客户填的，必须先净化再进草稿。净化不过就整段丢掉，
    # 宁可退回通用称呼，也不能把客户原文当称呼发给客户。
    safe_name = safe_display_name(sender_name)
    parts = [part for part in safe_name.split() if part]
    family = parts[0] if family_first and parts else (parts[-1] if parts else safe_name)
    given = parts[-1] if family_first and len(parts) > 1 else (parts[0] if parts else safe_name)
    pronouns = {"Sie", "vous", "Lei", "usted", "Вы", "u", "Prezado(a)"}
    if address_form == "first_name":
        called = given
    elif address_form in pronouns:
        called = address_form
    elif address_form in {"Mr.", "様", "님", "Sayın", "Anh/Chị", "คุณ", "Bapak/Ibu", "Pan/Pani"}:
        called = f"{address_form} {family}".strip()
    elif address_form:
        called = f"{address_form} {family}".strip()
    else:
        called = safe_name
    trace.append({"step": "address", "detail": called})
    if given and text.startswith("Hello there"):
        text = text.replace("Hello there", f"Hello {given}", 1)
    return text


def _greeting(text: str, language: str, timezone_name: str, now: datetime, enabled: bool, trace: Trace) -> str:
    try:
        hour = now.astimezone(ZoneInfo(timezone_name)).hour
    except Exception:
        hour = now.hour
    if not enabled or hour >= 22 or hour < 6:
        bucket = "neutral"
    elif hour < 12:
        bucket = "morning"
    elif hour < 18:
        bucket = "afternoon"
    else:
        bucket = "evening"
    trace.append({"step": "greeting", "detail": bucket})
    return text


def _holiday(text: str, profile: dict[str, object], now: datetime, trace: Trace) -> str:
    fixed = profile.get("fixed_holidays") or []
    today = now.strftime("%m-%d")
    windows = profile.get("ramadan_windows") or []
    hit = today in fixed if isinstance(fixed, list) else False
    if isinstance(windows, list):
        for window in windows:
            if isinstance(window, dict) and str(window.get("start")) <= now.date().isoformat() <= str(window.get("end")):
                hit = True
    if hit:
        text = text.replace("限时优惠", "")
        trace.append({"step": "holiday", "detail": today})
    return text


def _length(text: str, language: str, channel: str, slots: dict[str, object], trace: Trace) -> str:
    low, high = length_bounds(language, channel)
    lines = expansion_lines(language, slots)
    index = 0
    while count_words(text, language) < low and index < len(lines):
        candidate = text.rstrip() + "\n" + lines[index]
        if count_words(candidate, language) > high:
            break
        text = candidate
        index += 1
    guard = 0
    while count_words(text, language) > high and guard < 20:
        pieces = text.split("\n")
        if len(pieces) <= 4:
            break
        pieces.pop(-3)
        text = "\n".join(pieces)
        guard += 1
    trace.append({"step": "length", "detail": str(count_words(text, language))})
    return text
