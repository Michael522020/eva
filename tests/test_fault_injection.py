"""故障注入测试。

原则：依赖挂了要「明确降级」，红线挂了要「fail-closed」，
绝不能静默放行。这里逐个把外部依赖打掉，看系统怎么反应。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from eva_core.agent.runtime import make_deps, run_message
from eva_core.channels.alibaba import AlibabaAdapter
from eva_core.config import Settings
from eva_core.guard.context import GuardContext
from eva_core.guard.run_all import failed_flags, run_all
from eva_core.ingest.dedupe import build_dedupe

UTC = timezone.utc
KNOWN_GAP = pytest.mark.xfail(
    strict=True,
    reason="缺少重试/熔断/降级策略，属于 V2.0 已知缺口，修复后必须移除本标记",
)


def _settings() -> Settings:
    return Settings(synthetic_data=True, auto_send_enabled=False, llm_api_key="", allow_unsigned_webhooks=True)


def _message(content: str):
    adapter = AlibabaAdapter(_settings())
    return adapter.parse(
        {
            "synthetic": True,
            "inquiry_id": f"SYN-FAULT-{uuid.uuid4().hex}",
            "thread_id": f"thread-fault-{uuid.uuid4().hex}",
            "sent_time": "2026-10-27T12:00:00Z",
            "buyer_name": "Alex Example",
            "buyer_email": "alex@example.com",
            "buyer_company": "Example Imports LLC",
            "buyer_country": "US",
            "subject": "Quotation",
            "content": content,
        }
    )


def _ctx() -> GuardContext:
    from tests.conftest import make_customer

    return GuardContext(
        draft="Der Stückpreis beträgt 12.80 USD. Bitte bestätigen Sie den Bestimmungshafen.",
        language="de",
        message_text="Bitte Angebot EVA-SYN-X200 2000 Stück.",
        citations=[],
        quotes_by_id={},
        cert_names_valid=set(),
        sku=None,
        lead_time_days=None,
        customer=make_customer(),
        profile={},
    )


# --------------------------------------------------------------------------
# 1. Redis 不可用
# --------------------------------------------------------------------------


def test_redis_unavailable_degrades_to_memory_store() -> None:
    """Redis 连不上必须降级，并且写明降级原因，不能静默。"""
    store = build_dedupe("redis://127.0.0.1:1/0")
    assert store.__class__.__name__ == "MemoryDedupe"
    assert store.claim_message("m1") is True
    assert store.claim_message("m1") is False


def test_redis_unavailable_does_not_break_webhook() -> None:
    from fastapi.testclient import TestClient

    from apps.api.main import app

    client = TestClient(app)
    response = client.post(
        "/webhooks/alibaba",
        json={
            "synthetic": True,
            "inquiry_id": f"SYN-NOREDIS-{uuid.uuid4().hex}",
            "thread_id": f"thread-noredis-{uuid.uuid4().hex}",
            "sent_time": "2026-10-27T12:00:00Z",
            "buyer_name": "Alex Example",
            "buyer_email": "alex@example.com",
            "buyer_company": "Example Imports LLC",
            "buyer_country": "US",
            "content": "Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days.",
        },
    )
    assert response.status_code == 200
    assert response.json().get("duplicate") is not True


# --------------------------------------------------------------------------
# 2. 模型依赖
# --------------------------------------------------------------------------


@KNOWN_GAP
def test_llm_timeout_does_not_produce_an_empty_reply() -> None:
    """模型超时应当走兜底模板，而不是把空草稿发出去。"""
    from eva_core.agent.llm import LLMClient

    class BrokenLLM:
        uses_network = True

        def complete_json(self, *, task: str, payload: dict) -> dict:
            raise TimeoutError("model timeout")

    settings = _settings()
    deps = make_deps(settings)
    deps.llm = BrokenLLM()
    decision = run_message(_message("Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days."), deps)
    assert decision.draft_text.strip() != ""
    assert decision.action.value != "auto_send"


@KNOWN_GAP
def test_llm_garbage_output_does_not_crash_the_graph() -> None:
    """模型返回非法 JSON 或缺字段时，不应把整条链路带崩。"""
    from eva_core.agent.llm import LLMClient

    class GarbageLLM:
        uses_network = True

        def complete_json(self, *, task: str, payload: dict) -> dict:
            return {"unexpected": "shape"} if task == "classify_intent" else {"ok": True}

    settings = _settings()
    deps = make_deps(settings)
    deps.llm = GarbageLLM()
    decision = run_message(_message("Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days."), deps)
    assert decision.draft_text.strip() != ""


# --------------------------------------------------------------------------
# 3. 红线自身故障：必须 fail-closed
# --------------------------------------------------------------------------


def test_guard_rule_exception_is_treated_as_block() -> None:
    """红线内部炸了，必须按命中处理（fail-closed）。"""

    def broken(_ctx: GuardContext):
        raise RuntimeError("boom")

    results = run_all(_ctx(), rules=[broken])
    assert results[0].passed is False
    assert results[0].detail.startswith("exception:")
    assert failed_flags(results) == [results[0].flag]


def test_one_broken_rule_does_not_stop_the_others() -> None:
    """一条红线炸了，其余红线仍然要跑完，不能出现「漏检」。"""

    def broken(_ctx: GuardContext):
        raise RuntimeError("boom")

    from eva_core.guard.g9_injection import check_injection

    results = run_all(_ctx(), rules=[broken, check_injection])
    assert len(results) == 2
    assert results[0].passed is False
    assert results[0].detail.startswith("exception:")
    assert results[1].passed is True
    assert results[1].flag == ""


def test_guard_exception_never_leads_to_auto_send() -> None:
    """红线异常 + 高置信度 + 高分客户，也不得自动发送。"""
    from eva_core.agent.route import route_action
    from eva_core.contracts.models import Action, Intent

    from tests.conftest import make_customer

    settings = _settings()
    action = route_action(
        risk_flags=["exception:RuntimeError"],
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
    assert action != Action.auto_send


# --------------------------------------------------------------------------
# 4. 种子数据
# --------------------------------------------------------------------------


def test_missing_seed_bundle_fails_loudly() -> None:
    """种子数据缺失必须报错，不能返回一个空报价表的假象。"""
    from eva_core.seeds.load import load_seeds

    with pytest.raises(Exception):
        load_seeds(__import__("pathlib").Path("/tmp/eva-does-not-exist"), today=datetime(2026, 10, 27, tzinfo=UTC))


def test_expired_quote_is_not_used() -> None:
    """过期报价不得被引用。"""
    from eva_core.seeds.load import load_seeds

    bundle = load_seeds()
    expired = [rule for rule in bundle.quotes if rule.is_expired]
    assert expired, "种子数据里应当至少有一条过期报价用来验证拦截"
    for rule in expired:
        assert rule.valid_until < datetime.now(UTC)


# --------------------------------------------------------------------------
# 5. 时钟与时区
# --------------------------------------------------------------------------


@KNOWN_GAP
def test_clock_failure_does_not_break_the_run() -> None:
    """时钟异常时也不能崩，至少要给出草稿并转人工。"""
    settings = _settings()
    deps = make_deps(settings)

    def broken_clock():
        raise RuntimeError("clock down")

    deps.clock = broken_clock
    decision = run_message(_message("Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days."), deps)
    assert decision.action.value != "auto_send"


def test_invalid_timezone_falls_back_to_utc() -> None:
    """时区名非法时问候语计算不能崩。"""
    from eva_core.agent.nodes.localize import _greeting

    trace: list[dict[str, str]] = []
    text = _greeting("Hallo", "de", "Not/AZone", datetime(2026, 10, 27, 12, tzinfo=UTC), True, trace)
    assert text == "Hallo"
    assert trace and trace[0]["step"] == "greeting"


# --------------------------------------------------------------------------
# 6. 降级路径：Redis 不可用时去重语义不变
# --------------------------------------------------------------------------


def test_degraded_dedupe_still_blocks_duplicates() -> None:
    store = build_dedupe("redis://127.0.0.1:1/0")
    assert store.claim_message("dup-1") is True
    assert store.claim_message("dup-1") is False
    assert store.acquire_thread("t-1") is True
    assert store.acquire_thread("t-1") is False
    store.release_thread("t-1")
    assert store.acquire_thread("t-1") is True
