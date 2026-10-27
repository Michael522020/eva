from datetime import datetime
from zoneinfo import ZoneInfo

from eva_core.agent.route import route_action
from eva_core.config import Settings
from eva_core.contracts.models import Action, Channel, Intent
from eva_core.outbound.send import deliver
from eva_core.outbound.window import in_send_window
from eva_core.contracts.models import ReplyDecision, SendResult
from tests.conftest import make_customer

UTC = ZoneInfo("UTC")


def _settings(**overrides: object) -> Settings:
    payload = {"synthetic_data": False, "auto_send_enabled": True, "llm_api_key": "", "auto_send_min_confidence": 0.85}
    payload.update(overrides)
    return Settings(**payload)


def test_auto_send_only_for_whitelist() -> None:
    settings = _settings()
    customer = make_customer(is_new=False)
    action = route_action(
        risk_flags=[],
        customer=customer,
        confidence=0.95,
        contains_price_or_leadtime=False,
        intent=Intent.spec,
        settings=settings,
        kill_switch=False,
        killed_languages=set(),
        killed_countries=set(),
        language="de",
    )
    assert action == Action.auto_send
    blocked = route_action(
        risk_flags=[],
        customer=customer,
        confidence=0.95,
        contains_price_or_leadtime=False,
        intent=Intent.price,
        settings=settings,
        kill_switch=False,
        killed_languages=set(),
        killed_countries=set(),
        language="de",
    )
    assert blocked == Action.review


def test_kill_switch_and_synthetic_block_auto_send() -> None:
    customer = make_customer(is_new=False)
    killed = route_action(
        risk_flags=[],
        customer=customer,
        confidence=0.95,
        contains_price_or_leadtime=False,
        intent=Intent.spec,
        settings=_settings(),
        kill_switch=True,
        killed_languages=set(),
        killed_countries=set(),
        language="de",
    )
    assert killed == Action.review
    synthetic = route_action(
        risk_flags=[],
        customer=customer,
        confidence=0.95,
        contains_price_or_leadtime=False,
        intent=Intent.spec,
        settings=_settings(synthetic_data=True, auto_send_enabled=True),
        kill_switch=False,
        killed_languages=set(),
        killed_countries=set(),
        language="de",
    )
    assert synthetic == Action.review


def test_new_customer_and_tier_d() -> None:
    settings = _settings()
    new_customer = route_action(
        risk_flags=[],
        customer=make_customer(is_new=True),
        confidence=0.99,
        contains_price_or_leadtime=False,
        intent=Intent.spec,
        settings=settings,
        kill_switch=False,
        killed_languages=set(),
        killed_countries=set(),
        language="en",
    )
    assert new_customer == Action.review
    rejected = route_action(
        risk_flags=[],
        customer=make_customer(tier="D", is_new=False),
        confidence=0.2,
        contains_price_or_leadtime=False,
        intent=Intent.non_business,
        settings=settings,
        kill_switch=False,
        killed_languages=set(),
        killed_countries=set(),
        language="en",
    )
    assert rejected == Action.reject


def test_send_window_and_retry() -> None:
    night = datetime(2026, 10, 27, 23, 0, tzinfo=UTC)
    assert in_send_window(channel=Channel.whatsapp, timezone_name="Europe/Berlin", now=night, start_hour=8, end_hour=20, urgent=False) is False
    assert in_send_window(channel=Channel.email, timezone_name="Europe/Berlin", now=night, start_hour=8, end_hour=20, urgent=False) is True
    reply = ReplyDecision(
        message_id="m",
        action=Action.review,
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
    sleeps: list[float] = []

    def fail_twice(item: ReplyDecision) -> SendResult:
        del item
        if len(sleeps) < 2:
            return SendResult(ok=False, channel=Channel.email, detail="失败")
        return SendResult(ok=True, channel=Channel.email, detail="成功")

    result = deliver(fail_twice, reply, sleeps.append)
    assert result.ok is True
    assert sleeps == [1, 4]
