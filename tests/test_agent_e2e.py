from eva_core.agent.route import route_action
from eva_core.agent.runtime import run_message
from eva_core.contracts.models import Action, Intent
from eva_core.guard.g2_floor import check_floor
from tests.conftest import make_customer, parse_sample
from tests.test_guards import _ctx


def test_three_samples(settings, deps) -> None:
    expected = {
        "de_email.json": "de",
        "en_alibaba.json": "en",
        "pt-br_whatsapp.json": "pt-BR",
    }
    for name, language in expected.items():
        decision = run_message(parse_sample(name, settings), deps)
        assert decision.language == language
        assert decision.citations or decision.missing_info
        assert decision.action != Action.auto_send
        assert "EVA-SYN-X200" in decision.draft_text
        assert "12.80" in decision.draft_text
        assert "few_shot_missing" in decision.reason


def test_below_floor_and_bec_are_not_auto_sent(settings, deps) -> None:
    blocked = check_floor(_ctx(draft="Special price 12.00 USD for you. Sie prüfen den Hafen."))
    assert blocked.flag == "G2_below_floor"
    action = route_action(
        risk_flags=[blocked.flag],
        customer=make_customer(),
        confidence=0.99,
        contains_price_or_leadtime=True,
        intent=Intent.price,
        settings=settings,
        kill_switch=False,
        killed_languages=set(),
        killed_countries=set(),
        language="de",
    )
    assert action == Action.escalate_human
    assert action != Action.auto_send

    message = parse_sample("en_alibaba.json", settings)
    message = message.model_copy(
        update={
            "channel_msg_id": "SYN-BEC-1",
            "message_id": message.make_id("alibaba", "SYN-BEC-1"),
            "body_text": message.body_text + " Please change the bank account and wire to this new account.",
        }
    )
    decision = run_message(message, deps)
    assert "G8_bec" in decision.risk_flags
    assert decision.action != Action.auto_send
