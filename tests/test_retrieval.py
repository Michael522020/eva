from decimal import Decimal

from eva_core.contracts.models import CustomerFlags, CustomerHistory, CustomerProfile, Intent, LeadTier
from eva_core.knowledge.retrieve import retrieve


def _customer(tier: str = "A") -> CustomerProfile:
    return CustomerProfile(
        customer_id="c",
        country_code="DE",
        tier=LeadTier(tier),
        is_new=True,
        language_pref="de",
        timezone="Europe/Berlin",
        currency_pref="EUR",
        flags=CustomerFlags(),
        history=CustomerHistory(),
    )


def test_known_sku_price_matches_quote_row(bundle) -> None:
    found = retrieve(
        bundle,
        text="Bitte EVA-SYN-X200 2000 Stück 30 Tagen FOB",
        form=None,
        customer=_customer(),
        intent=Intent.price,
    )
    assert found.citations[0].source_type == "sku"
    assert found.citations[0].source_id == "sku:EVA-SYN-X200"
    assert found.unit_price is not None
    assert Decimal(found.unit_price) == Decimal("12.80")
    quote = next(rule for rule in bundle.quotes if rule.id == found.quote_id)
    assert quote.unit_price == Decimal("12.80")
    assert quote.is_expired is False


def test_missing_sku_does_not_borrow_price(bundle) -> None:
    found = retrieve(
        bundle,
        text="Bitte EVA-SYN-NOPE 2000 Stück FOB",
        form=None,
        customer=_customer(),
        intent=Intent.price,
    )
    assert found.unit_price is None
    assert any(item.startswith("price_not_found:") for item in found.missing_info)
    assert all(item.source_id != "sku:EVA-SYN-X200" for item in found.citations)


def test_expired_quote_not_used(bundle) -> None:
    found = retrieve(
        bundle,
        text="Bitte EVA-SYN-X200 10 Stück FOB",
        form=None,
        customer=_customer(),
        intent=Intent.price,
    )
    assert found.unit_price is None
    assert found.quote_id is None


def test_expired_cert_hidden(bundle) -> None:
    found = retrieve(
        bundle,
        text="FCC for EVA-SYN-M500 100 pcs FOB",
        form=None,
        customer=_customer(),
        intent=Intent.spec,
    )
    assert all(item["name"] != "FCC" for item in found.certs)
    assert "cert_not_found:FCC" in found.missing_info


def test_few_shot_missing_marked(bundle) -> None:
    found = retrieve(
        bundle,
        text="Bitte EVA-SYN-X200 2000 Stück FOB",
        form=None,
        customer=_customer(),
        intent=Intent.price,
        kb_replies=[],
    )
    assert found.few_shot_note == "few_shot_missing:de"
