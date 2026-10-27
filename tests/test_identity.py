from datetime import datetime
from zoneinfo import ZoneInfo

from eva_core.contracts.models import CustomerFlags, CustomerHistory, CustomerProfile, LeadTier, Sender
from eva_core.identity.customer_match import KnownCustomer, match_customer
from eva_core.identity.lang_detect import detect_language, resolve_reply_language
from tests.conftest import parse_sample

UTC = ZoneInfo("UTC")


def test_samples_languages(settings, capsys) -> None:
    expected = {
        "de_email.json": "de",
        "en_alibaba.json": "en",
        "pt-br_whatsapp.json": "pt-BR",
    }
    for name, language in expected.items():
        message = parse_sample(name, settings)
        detected, _confidence = detect_language(message.body_text, message.sender.country_code)
        print(f"{name} 期望 {language} 实际 {detected}")
        assert detected == language
    assert "es" not in capsys.readouterr().out.split("pt-br_whatsapp.json")[1]


def test_brazil_portuguese_is_not_spanish() -> None:
    text = (
        "Olá, obrigado. Precisamos do preço e do prazo do modelo EVA-SYN-X200, "
        "quantidade 2000 peças em 30 dias FOB. Você confirma o pagamento?"
    )
    detected, _confidence = detect_language(text, "BR")
    assert detected == "pt-BR"
    assert detected != "es"


def test_short_text_does_not_guess() -> None:
    detected, confidence = detect_language("price?", "DE")
    assert detected is None
    assert confidence == 0.0


def test_language_priority() -> None:
    language, update = resolve_reply_language(
        language_pref="de",
        detected_language="en",
        detected_confidence=0.99,
        word_count=10,
        country_code="US",
    )
    assert language == "de"
    assert update is False
    language, update = resolve_reply_language(
        language_pref="de",
        detected_language="en",
        detected_confidence=0.99,
        word_count=40,
        country_code="US",
    )
    assert language == "en"
    assert update is True
    language, _update = resolve_reply_language(
        language_pref=None,
        detected_language=None,
        detected_confidence=0,
        word_count=1,
        country_code="DE",
    )
    assert language == "de"
    language, _update = resolve_reply_language(
        language_pref=None,
        detected_language=None,
        detected_confidence=0,
        word_count=1,
        country_code=None,
    )
    assert language == "en"


def test_customer_match_order() -> None:
    existing = CustomerProfile(
        customer_id="known",
        country_code="DE",
        tier=LeadTier.B,
        is_new=False,
        language_pref="de",
        timezone="Europe/Berlin",
        currency_pref="EUR",
        flags=CustomerFlags(),
        history=CustomerHistory(),
        company_name="Beispiel GmbH",
        domain="beispiel.example",
    )
    known = [KnownCustomer(profile=existing, email="alex.beispiel@beispiel.example", company_name="Beispiel GmbH")]
    by_email = match_customer(
        Sender(name="Alex", email="alex.beispiel@beispiel.example", company="其他"),
        known,
        language="de",
        currency_pref="EUR",
    )
    assert by_email.customer_id == "known"
    by_domain = match_customer(
        Sender(name="Alex", email="new@beispiel.example", company=None),
        known,
        language="de",
        currency_pref="EUR",
    )
    assert by_domain.customer_id == "known"
    by_company = match_customer(
        Sender(name="Alex", email="buyer@gmail.com", company="Beispiel GmbH"),
        known,
        language="de",
        currency_pref="EUR",
    )
    assert by_company.customer_id == "known"
    fresh = match_customer(
        Sender(name="Ana", email="ana@other.example", company="Outra Ltda", country_code="BR"),
        known,
        language="pt-BR",
        currency_pref="BRL",
    )
    assert fresh.is_new is True
    assert fresh.timezone == "America/Sao_Paulo"


def test_fuzzy_below_threshold_creates_new() -> None:
    existing = CustomerProfile(
        customer_id="known",
        country_code="US",
        tier=LeadTier.C,
        is_new=False,
        language_pref="en",
        timezone="America/New_York",
        currency_pref="USD",
        flags=CustomerFlags(),
        history=CustomerHistory(),
        company_name="Completely Different Industries",
    )
    fresh = match_customer(
        Sender(name="A", email="a@gmail.com", company="Another Name"),
        [KnownCustomer(profile=existing, email="old@gmail.com", company_name=existing.company_name)],
        language="en",
        currency_pref="USD",
    )
    assert fresh.is_new is True
    assert datetime.now(UTC).tzinfo is not None
