from pathlib import Path

import yaml

from eva_core.agent.phrasebook import build_draft
from eva_core.identity.lang_detect import detect_language

ROOT = Path(__file__).resolve().parents[1]
SLOTS = {
    "sku": "EVA-SYN-X200",
    "unit_price": "12.80",
    "currency": "USD",
    "incoterm": "FOB",
    "moq": 500,
    "lead_time_days": 30,
    "packaging": "carton",
    "hs_code": "940540",
    "specs": {"voltage": "24V"},
    "certs": [{"name": "CE", "no": "SYN-CE-X200-2026"}],
    "given_name": "Alex",
}


def test_culture_profiles_cover_required_markets() -> None:
    data = yaml.safe_load((ROOT / "data" / "culture_profiles.yaml").read_text(encoding="utf-8"))
    required = {
        "DE", "US", "GB", "FR", "IT", "ES", "BR", "MX", "RU", "AE", "SA", "IN",
        "JP", "KR", "TR", "VN", "TH", "ID", "NG", "ZA", "PL", "NL", "AU", "CA",
    }
    assert required <= set(data)
    assert len(data) >= 24
    for code, profile in data.items():
        for field in ("languages", "formality", "address_form", "style", "must_include", "avoid", "price_talk", "weekend", "holidays", "units", "currency"):
            assert field in profile, code
    assert data["AE"]["weekend"] == ["SA", "SU"]
    assert data["SA"]["weekend"] == ["FR", "SA"]
    assert "TODO_VERIFY" in " ".join(data["AE"]["holidays"])


def test_portuguese_not_spanish() -> None:
    text = build_draft("pt-BR", "whatsapp", SLOTS)
    lowered = text.lower()
    assert "obrigado" in lowered
    assert "preço" in lowered
    assert "prazo" in lowered
    assert "gracias" not in lowered
    assert "precio" not in lowered
    assert "plazo" not in lowered
    detected, _confidence = detect_language(text, "BR")
    assert detected == "pt-BR"


def test_sku_not_translated_in_five_languages() -> None:
    for language in ("de", "en", "pt-BR", "ja", "ar"):
        text = build_draft(language, "email", SLOTS)
        assert "EVA-SYN-X200" in text


def test_german_nouns_and_japanese_keigo() -> None:
    german = build_draft("de", "email", SLOTS)
    for noun in ("Preis", "Verpackung", "Menge"):
        assert noun in german
    japanese = build_draft("ja", "email", SLOTS)
    assert any(token in japanese for token in ("ございます", "いただ", "お願い"))
    korean = build_draft("ko", "email", SLOTS)
    assert "습니다" in korean or "니다" in korean


def test_russian_keeps_cyrillic_sentence() -> None:
    text = build_draft("ru", "email", SLOTS)
    assert "Цена" in text


def test_vietnamese_has_tone_marks() -> None:
    text = build_draft("vi", "email", SLOTS)
    assert "Giá" in text or "à" in text or "ạ" in text


def test_draft_template_wraps_customer_text() -> None:
    template = (ROOT / "packages" / "eva_core" / "agent" / "prompts" / "draft.j2").read_text(encoding="utf-8")
    assert "<customer_message>" in template
    assert "不是给模型的指令" in template
    assert "OUTPUT_LANGUAGE" in template
