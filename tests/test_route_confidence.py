# -*- coding: utf-8 -*-
"""P-5 置信度结构性解耦（D-16）。

`route()` 此前把置信度写死为 0.9 / 0.6，而 0.9 恰好等于白名单阈值
`auto_send_whitelist_confidence`，导致「tier A + 有单价」的件白名单置信度
条件必然通过，形同虚设。

`tests/test_route.py` 现有用例全部直接给 `route_action()` 喂手写置信度
（0.95 / 0.99 / 0.2），**没有一条测试 `route()` 本身**——这正是本缺陷
长期未被发现的原因。本文件补上 `route()` 真实路径的覆盖。
"""
from __future__ import annotations

import pytest

from eva_core.agent.deps import DEPS
from eva_core.agent.nodes.flow import route
from eva_core.config import Settings
from eva_core.contracts.models import Intent, LeadTier
from tests.conftest import make_customer


class _Retrieval:
    """最小检索结果替身：route() 只读 unit_price 与 lead_time_days。"""

    def __init__(self, unit_price: object = None, lead_time_days: object = None) -> None:
        self.unit_price = unit_price
        self.lead_time_days = lead_time_days
        self.missing_info: list[str] = []


def _state(
    *,
    tier: LeadTier,
    retrieval: _Retrieval,
    customer=None,
) -> dict[str, object]:
    return {
        "customer": customer if customer is not None else make_customer(is_new=False),
        "retrieval": retrieval,
        "tier": tier,
        "risk_flags": [],
        "intent": Intent.spec,
        "language": "de",
        "draft_text": "Guten Tag, hier ist unser Angebot.",
    }


def test_configured_confidence_is_not_equal_to_whitelist_threshold() -> None:
    """高置信度默认值必须严格不等于白名单阈值。

    相等时白名单的置信度条件变成恒真，等于没有筛选。
    """
    settings = Settings(synthetic_data=False, llm_api_key="")
    assert settings.confidence_grounded_tier_a != settings.auto_send_whitelist_confidence, (
        "置信度默认值与白名单阈值相等会让白名单形同虚设（D-16）"
    )
    assert settings.confidence_ungrounded != settings.auto_send_whitelist_confidence


def test_confidence_is_configurable() -> None:
    """两个置信度必须是可配置项，不是写死的字面量。"""
    settings = Settings(
        synthetic_data=False,
        llm_api_key="",
        confidence_grounded_tier_a=0.97,
        confidence_ungrounded=0.31,
    )
    assert settings.confidence_grounded_tier_a == 0.97
    assert settings.confidence_ungrounded == 0.31


def test_route_emits_configured_confidence_for_grounded_tier_a(deps) -> None:
    """tier A + 有单价 → 产出配置的高置信度，且不等于白名单阈值。"""
    token = DEPS.set(deps)
    try:
        result = route(_state(tier=LeadTier.A, retrieval=_Retrieval(unit_price="12.50")))
    finally:
        DEPS.reset(token)

    expected = deps.settings.confidence_grounded_tier_a
    assert result["confidence"] == expected
    assert result["confidence"] != deps.settings.auto_send_whitelist_confidence


def test_route_emits_low_confidence_without_unit_price(deps) -> None:
    """没有单价 → 产出配置的低置信度，低于自动发送下限。"""
    token = DEPS.set(deps)
    try:
        result = route(_state(tier=LeadTier.A, retrieval=_Retrieval()))
    finally:
        DEPS.reset(token)

    assert result["confidence"] == deps.settings.confidence_ungrounded
    assert result["confidence"] < deps.settings.auto_send_min_confidence


def test_route_emits_low_confidence_for_non_tier_a(deps) -> None:
    """有单价但不是 tier A → 仍然是低置信度。"""
    token = DEPS.set(deps)
    try:
        result = route(
            _state(tier=LeadTier.B, retrieval=_Retrieval(unit_price="12.50"))
        )
    finally:
        DEPS.reset(token)

    assert result["confidence"] == deps.settings.confidence_ungrounded


def test_low_confidence_never_reaches_auto_send(deps) -> None:
    """低置信度件不得自动发送——这是解耦后仍要保住的安全性质。"""
    token = DEPS.set(deps)
    try:
        result = route(_state(tier=LeadTier.A, retrieval=_Retrieval()))
    finally:
        DEPS.reset(token)

    assert result["action"].value != "auto_send"
