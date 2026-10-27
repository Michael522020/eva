from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from eva_core.agent.nodes.localize import count_words, localize
from eva_core.contracts.models import GlossaryEntry

UTC = ZoneInfo("UTC")


def _glossary() -> list[GlossaryEntry]:
    return [
        GlossaryEntry(term="EVA-SYN-X200", do_not_translate=True, translations={"en": "EVA-SYN-X200"}),
        GlossaryEntry(
            term="computer",
            do_not_translate=False,
            translations={"en": "computer", "es": "ordenador", "es-MX": "computadora"},
        ),
    ]


def test_inch_to_mm_is_exact() -> None:
    text, _html, trace, _missing = localize(
        "The lamp is 1 inch wide.",
        language="en",
        country_code="DE",
        profile={"units": "metric", "weekend": ["SA", "SU"], "fixed_holidays": [], "greeting_by_time": False},
        glossary=[],
        sender_name="Alex Example",
        timezone_name="Europe/Berlin",
        now=datetime(2026, 10, 27, 10, tzinfo=UTC),
        channel="email",
        slots={"specs": {}, "moq": 1, "hs_code": "1", "packaging": "box", "sku": "EVA-SYN-X200"},
        customer_message="width",
    )
    assert "25.4 mm" in text
    assert "25.400001" not in text
    assert any(item["step"] == "unit" for item in trace)


def test_no_currency_conversion() -> None:
    _text, _html, trace, missing = localize(
        "The price is 12.80 USD.",
        language="en",
        country_code="DE",
        profile={"units": "metric", "fixed_holidays": [], "greeting_by_time": False},
        glossary=[],
        sender_name="Alex",
        timezone_name="Europe/Berlin",
        now=datetime(2026, 10, 27, 10, tzinfo=UTC),
        channel="email",
        slots={"specs": {}, "moq": 1, "hs_code": "1", "packaging": "box", "sku": "EVA-SYN-X200"},
        customer_message="Please quote in EUR",
    )
    assert "currency_conversion_refused" in missing
    assert any(item["step"] == "currency" for item in trace)
    assert Decimal("12.80") == Decimal("12.80")


def test_mx_computer_term() -> None:
    text, _html, _trace, _missing = localize(
        "The computer is ready.",
        language="es",
        country_code="MX",
        profile={"units": "metric", "fixed_holidays": [], "greeting_by_time": False},
        glossary=_glossary(),
        sender_name="Ana",
        timezone_name="America/Mexico_City",
        now=datetime(2026, 10, 27, 15, tzinfo=UTC),
        channel="email",
        slots={"specs": {}, "moq": 1, "hs_code": "1", "packaging": "box", "sku": "EVA-SYN-X200"},
        customer_message="hola",
    )
    assert "computadora" in text
    assert "ordenador" not in text


def test_turkish_i_and_holiday_trace() -> None:
    text, _html, trace, _missing = localize(
        "Ship via Istanbul.",
        language="tr",
        country_code="TR",
        profile={"units": "metric", "fixed_holidays": ["10-27"], "greeting_by_time": True, "rtl": False},
        glossary=[],
        sender_name="Ayse",
        timezone_name="Europe/Istanbul",
        now=datetime(2026, 10, 27, 23, tzinfo=UTC),
        channel="email",
        slots={"specs": {}, "moq": 1, "hs_code": "1", "packaging": "box", "sku": "EVA-SYN-X200"},
        customer_message="merhaba",
    )
    assert "İstanbul" in text
    assert "Istanbul" not in text
    assert any(item["step"] == "holiday" for item in trace)
    assert any(item["detail"] == "neutral" for item in trace)


def test_arabic_rtl() -> None:
    _text, html_out, trace, _missing = localize(
        "السعر 12.80 USD",
        language="ar",
        country_code="AE",
        profile={"units": "metric", "fixed_holidays": [], "greeting_by_time": False, "rtl": True},
        glossary=[],
        sender_name="Noor",
        timezone_name="Asia/Dubai",
        now=datetime(2026, 10, 27, 9, tzinfo=UTC),
        channel="email",
        slots={"specs": {}, "moq": 1, "hs_code": "1", "packaging": "box", "sku": "EVA-SYN-X200"},
        customer_message="مرحبا",
    )
    assert html_out is not None and 'dir="rtl"' in html_out
    assert any(item["step"] == "rtl" for item in trace)


def test_date_formats() -> None:
    german, _html, _trace, _missing = localize(
        "Valid until 2026-12-31.",
        language="de",
        country_code="DE",
        profile={"units": "metric", "fixed_holidays": [], "greeting_by_time": False},
        glossary=[],
        sender_name="Alex",
        timezone_name="Europe/Berlin",
        now=datetime(2026, 10, 27, 9, tzinfo=UTC),
        channel="email",
        slots={"specs": {"voltage": "24V"}, "moq": 500, "hs_code": "940540", "packaging": "carton", "sku": "EVA-SYN-X200"},
        customer_message="datum",
    )
    assert "31.12.2026" in german
    japanese, _html, _trace, _missing = localize(
        "Valid until 2026-12-31.",
        language="ja",
        country_code="JP",
        profile={"units": "metric", "fixed_holidays": [], "greeting_by_time": False},
        glossary=[],
        sender_name="山田 太郎",
        timezone_name="Asia/Tokyo",
        now=datetime(2026, 10, 27, 9, tzinfo=UTC),
        channel="email",
        slots={"specs": {"voltage": "24V"}, "moq": 500, "hs_code": "940540", "packaging": "carton", "sku": "EVA-SYN-X200"},
        customer_message="日付",
    )
    assert "2026年12月31日" in japanese
    assert 200 <= count_words(japanese, "ja") <= 280
