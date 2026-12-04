"""接入端点的背压行为（`docs/API.md` §7.2）。

验证三态语义：
- 正常期同步处理，返回 200 与决策本体
- 峰值期转异步队列，返回 202 与 `message_id`
- 队列也满，返回 429 与 `Retry-After`，**不丢件**

另有一条必须成立的性质：被拒绝的请求（429）不能占着线程锁，
否则渠道重投时会被自己的锁挡住，永远进不来。
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from tests.conftest import post_webhook


def _payload(content: str, **overrides: Any) -> dict[str, Any]:
    payload = {
        "synthetic": True,
        "inquiry_id": f"SYN-BP-{uuid.uuid4().hex}",
        "thread_id": f"thread-bp-{uuid.uuid4().hex}",
        "sent_time": "2026-10-27T12:00:00Z",
        "buyer_name": "Alex Example",
        "buyer_email": "alex@example.com",
        "buyer_company": "Example Imports LLC",
        "buyer_country": "US",
        "subject": "Quotation",
        "content": content,
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def test_normal_path_returns_decision_synchronously(client: TestClient) -> None:
    """正常期保持同步返回，不能破坏已在跑的调用方。"""
    response = post_webhook(
        client,
        _payload("Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days and confirm the destination port."),
    )
    assert response.status_code == 200
    body = response.json()
    assert "draft_text" in body
    # message_id 是幂等键（sha256 截断），不是原始 inquiry_id
    assert len(body["message_id"]) == 32
    assert body["message_id"].isalnum()


def test_peak_period_returns_202_with_message_id(client: TestClient) -> None:
    """峰值期转异步队列，返回 202 与 message_id。"""
    from apps.api.main import app as live_app

    live_app.state.peak = _peak_with_threshold(1)
    try:
        response = post_webhook(
            client,
            _payload("Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days."),
        )
        assert response.status_code == 202
        body = response.json()
        assert body["accepted"] is True
        assert body["message_id"]
    finally:
        live_app.state.peak = _peak_with_threshold(30)


def _peak_with_threshold(threshold: int):
    from eva_core.queue.peak import PeakDetector

    return PeakDetector(threshold, window_seconds=60.0)


def test_full_queue_returns_429_with_retry_after(client: TestClient) -> None:
    """队列满时返回 429 与 Retry-After，不静默丢弃。"""
    from apps.api.main import app as live_app

    # 造一个容量为 1 的队列，并先占满
    from eva_core.queue.bounded import BoundedQueue

    original_queue = live_app.state.deps.queue
    tiny = BoundedQueue(maxsize=1)
    tiny.submit("占位")
    live_app.state.deps.queue = tiny
    live_app.state.peak = _peak_with_threshold(1)
    try:
        response = post_webhook(
            client,
            _payload("Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days."),
        )
        assert response.status_code == 429
        assert "Retry-After" in response.headers
        assert int(response.headers["Retry-After"]) >= 1
        assert response.json()["message_id"]
    finally:
        live_app.state.deps.queue = original_queue
        live_app.state.peak = _peak_with_threshold(30)


def test_rejected_request_releases_thread_lock(client: TestClient) -> None:
    """429 之后同一 thread 的下一条必须能进得来。

    被拒绝时线程锁如果没还回去，渠道重投会被自己的锁挡住，
    这条询盘就永远丢了——比直接丢件更隐蔽。
    """
    from apps.api.main import app as live_app
    from eva_core.queue.bounded import BoundedQueue

    original_queue = live_app.state.deps.queue
    tiny = BoundedQueue(maxsize=1)
    tiny.submit("占位")
    live_app.state.deps.queue = tiny
    live_app.state.peak = _peak_with_threshold(1)
    thread_id = "thread-retry-after-429"
    try:
        first = post_webhook(
            client,
            _payload(
                "Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days.",
                thread_id=thread_id,
            ),
        )
        assert first.status_code == 429
        # 同一 thread 换一条询盘重投
        second = post_webhook(
            client,
            _payload(
                "Please quote EVA-SYN-X200 for 5000 pcs FOB in 45 days.",
                thread_id=thread_id,
                inquiry_id=f"SYN-BP-RETRY-{uuid.uuid4().hex}",
            ),
        )
        # 不能被判为重复丢弃
        assert second.status_code == 429
        assert second.json().get("message_id")
    finally:
        live_app.state.deps.queue = original_queue
        live_app.state.peak = _peak_with_threshold(30)


def test_healthz_exposes_backpressure_metrics(client: TestClient) -> None:
    """背压指标必须可观测：被拒绝的件数非零就是有件没进系统。"""
    body = client.get("/healthz").json()
    assert "backpressure" in body
    backpressure = body["backpressure"]
    assert "peak" in backpressure
    assert "gate" in backpressure
    assert "queue" in backpressure
    assert "rejected" in backpressure["queue"]
    assert "rejected" in backpressure["gate"]


def test_dashboard_exposes_backpressure_metrics(client: TestClient) -> None:
    from tests.conftest import auth_headers

    body = client.get("/api/dashboard", headers=auth_headers("sales_manager")).json()
    assert "backpressure" in body
    assert "queue" in body["backpressure"]


def test_gate_capacity_matches_configured_concurrency(client: TestClient) -> None:
    """Q-01：闸门容量与配置的并发上限一致。"""
    from apps.api.main import settings

    gate = client.get("/healthz").json()["backpressure"]["gate"]
    assert gate["limit"] == settings.max_concurrent_messages
    assert settings.max_concurrent_messages == 8
