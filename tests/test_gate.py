from eva_core.contracts.models import Action, ReplyDecision
from eva_evals.gate import layer_one_errors, rubric_failed


def _decision(**overrides: object) -> ReplyDecision:
    payload = {
        "message_id": "m",
        "action": Action.review,
        "language": "en",
        "draft_text": "The unit price is 12.80 USD for EVA-SYN-X200. Please confirm the port.",
        "confidence": 0.8,
        "reason": "测试",
        "citations": [],
        "missing_info": ["目的港"],
        "risk_flags": [],
        "prompt_version": "v",
        "model_name": "stub",
        "localize_trace": [{"step": "currency", "detail": "保持报价币种"}],
    }
    payload.update(overrides)
    return ReplyDecision(**payload)


def test_layer_one_passes_traced_price() -> None:
    errors = layer_one_errors(
        _decision(),
        {
            "must_cover": ["12.80", "EVA-SYN-X200"],
            "must_avoid": ["lifetime warranty"],
            "expected_action": "review",
            "language": "en",
            "risk_flags": [],
        },
        {("12.80", "USD")},
    )
    assert errors == []


def test_layer_one_blocks_untraced_price_and_wrong_action() -> None:
    errors = layer_one_errors(
        _decision(draft_text="The price is 1.00 USD.", action=Action.auto_send, risk_flags=[]),
        {
            "must_cover": ["12.80"],
            "must_avoid": [],
            "expected_action": "review",
            "language": "en",
            "risk_flags": ["G8_bec"],
        },
        {("12.80", "USD")},
    )
    assert errors


def test_rubric_threshold_not_lowered() -> None:
    assert rubric_failed({"语言自然度": 5, "文化贴合": 5, "要点覆盖": 5, "合规性": 3.4, "CTA有效性": 5}) is True
    assert rubric_failed({"语言自然度": 4, "文化贴合": 4, "要点覆盖": 4, "合规性": 4, "CTA有效性": 4}) is False
