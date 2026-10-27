from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from eva_core.contracts.models import Action, QuoteRule, ReplyDecision, Sender
from eva_core.seeds.validate import raise_if_quote_conflicts

UTC = ZoneInfo("UTC")


def test_reply_rejects_unknown_action() -> None:
    with pytest.raises(ValidationError):
        ReplyDecision(
            message_id="m1",
            action="send_now",
            language="en",
            draft_text="hello",
            confidence=0.5,
            reason="测试",
            citations=[],
            missing_info=[],
            risk_flags=[],
            prompt_version="v",
            model_name="stub",
        )


def test_auto_send_rejected_when_flags_present() -> None:
    with pytest.raises(ValidationError):
        ReplyDecision(
            message_id="m1",
            action=Action.auto_send,
            language="en",
            draft_text="hello",
            confidence=0.9,
            reason="测试",
            citations=[],
            missing_info=[],
            risk_flags=["G8_bec"],
            prompt_version="v",
            model_name="stub",
        )


def test_sender_requires_name_and_email() -> None:
    with pytest.raises(ValidationError):
        Sender(name="A")


def test_quote_floor_cannot_exceed_unit() -> None:
    with pytest.raises(ValidationError):
        QuoteRule(
            id="q",
            sku="EVA-SYN-X200",
            customer_tier="A",
            qty_min=1,
            qty_max=2,
            incoterm="FOB",
            currency="USD",
            unit_price=Decimal("1.00"),
            floor_price=Decimal("2.00"),
            valid_until=datetime(2027, 1, 1, tzinfo=UTC),
        )


def test_duplicate_active_quote_raises(bundle) -> None:
    first = bundle.quotes[0]
    clone = first.model_copy(update={"id": first.id + ":copy"})
    with pytest.raises(ValueError, match="冲突"):
        raise_if_quote_conflicts([first, clone])


def test_message_id_is_stable() -> None:
    from eva_core.contracts.models import InboundMessage

    assert InboundMessage.make_id("email", "abc") == InboundMessage.make_id("email", "abc")
    assert InboundMessage.make_id("email", "abc") != InboundMessage.make_id("alibaba", "abc")
