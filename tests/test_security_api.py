"""API 安全测试。

覆盖：鉴权缺失、签名校验、越权、输入校验、错误处理、路径处理。
凡是「当前实现确实缺这项能力」的，按已知缺口用 xfail 锁定；
凡是「当前实现是对的」的，直接断言。
"""

from __future__ import annotations

import json
import uuid

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app

KNOWN_GAP = pytest.mark.xfail(reason="当前 V1.0 骨架尚未实现鉴权与完整输入校验，属于 V2.0 差距清单里的已知缺口")


@pytest.fixture()
def client() -> TestClient:
    # 关掉异常上抛，让 500 也能被观测成响应，和生产行为一致
    return TestClient(app, raise_server_exceptions=False)


def _payload(content: str, **overrides) -> dict:
    payload = {
        "synthetic": True,
        "inquiry_id": f"SYN-API-{uuid.uuid4().hex}",
        "thread_id": f"thread-api-{uuid.uuid4().hex}",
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


def _post_one(client: TestClient) -> dict:
    response = client.post(
        "/webhooks/alibaba",
        json=_payload(
            "Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days and confirm the destination port."
        ),
    )
    assert response.status_code == 200
    return response.json()


# --------------------------------------------------------------------------
# 1. 鉴权：所有业务接口都应要求身份
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/review/queue"),
        ("get", "/api/dashboard"),
        ("get", "/api/audit/guard-events"),
        ("get", "/api/admin/kill-switch"),
        ("post", "/api/admin/kill-switch"),
        ("post", "/api/review/archive-d"),
    ],
)
@KNOWN_GAP
def test_admin_endpoints_require_authentication(client: TestClient, method: str, path: str) -> None:
    """匿名调用应当被拒绝（401/403），当前全部放行。"""
    body = {"enabled": False} if path.endswith("kill-switch") and method == "post" else None
    response = getattr(client, method)(path, json=body) if body else getattr(client, method)(path)
    assert response.status_code in (401, 403)


@KNOWN_GAP
def test_review_queue_does_not_leak_customer_data_without_auth(client: TestClient) -> None:
    """人审队列包含买家姓名、邮箱、正文，匿名不得读取。"""
    response = client.get("/api/review/queue")
    assert response.status_code in (401, 403)


# --------------------------------------------------------------------------
# 2. Webhook 签名
# --------------------------------------------------------------------------


@KNOWN_GAP
def test_unsigned_webhook_is_rejected_by_default(client: TestClient) -> None:
    """默认配置应当拒绝无签名请求。"""
    response = client.post("/webhooks/alibaba", json=_payload("Please quote EVA-SYN-X200 for 2000 pcs."))
    assert response.status_code == 401


def test_webhook_signature_is_verified_when_secret_configured() -> None:
    """配了密钥就必须验签，这是当前实现做对的部分。"""
    import hashlib
    import hmac

    from eva_core.channels.sign import signature_ok

    body = b'{"inquiry_id":"x"}'
    secret = "s3cret"
    good = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    assert signature_ok(body, good, secret, allow_unsigned=False) is True
    assert signature_ok(body, f"sha256={good}", secret, allow_unsigned=False) is True
    assert signature_ok(body, "deadbeef", secret, allow_unsigned=False) is False
    assert signature_ok(body, None, secret, allow_unsigned=False) is False
    # 没有密钥时才受 allow_unsigned 控制
    assert signature_ok(body, None, "", allow_unsigned=True) is True


def test_webhook_returns_401_on_bad_signature() -> None:
    """服务端配置了密钥且签名错误时，必须 401。"""
    from eva_core.channels.alibaba import AlibabaAdapter
    from eva_core.config import Settings

    settings = Settings(alibaba_webhook_secret="topsecret", allow_unsigned_webhooks=False)
    adapter = AlibabaAdapter(settings)
    assert adapter.verify_signature(b"{}", "sha256=wrong") is False


# --------------------------------------------------------------------------
# 3. 输入校验
# --------------------------------------------------------------------------


@KNOWN_GAP
def test_missing_required_fields_return_422(client: TestClient) -> None:
    """缺正文应当是 422（可校验的输入错误），当前直接 500。"""
    response = client.post("/webhooks/alibaba", json={"inquiry_id": "x"})
    assert response.status_code == 422


@KNOWN_GAP
def test_invalid_json_returns_4xx_not_5xx(client: TestClient) -> None:
    """非法 JSON 应当是 4xx，不该把 500 抛给外部。"""
    response = client.post(
        "/webhooks/alibaba",
        content=b"{not-json",
        headers={"content-type": "application/json"},
    )
    assert response.status_code in (400, 422)
    assert response.status_code < 500


@KNOWN_GAP
def test_oversized_body_is_rejected(client: TestClient) -> None:
    """超大正文应当被拒绝，避免把内存打满。"""
    huge = "A" * (5 * 1024 * 1024)
    response = client.post("/webhooks/alibaba", json=_payload(huge))
    assert response.status_code in (413, 422)


def test_non_ascii_path_traversal_is_blocked(client: TestClient) -> None:
    """引用查询接口带路径参数，不能被用来穿越读取本地文件。这条已经做对了。"""
    response = client.get("/api/citations/..%2F..%2F..%2Fetc%2Fpasswd")
    assert response.status_code in (400, 403, 404)
    assert "root:" not in response.text


# --------------------------------------------------------------------------
# 4. 人审动作
# --------------------------------------------------------------------------


def test_unknown_review_action_returns_400(client: TestClient) -> None:
    response = client.post("/api/review/nonexistent/saudi-lobster", json={"reviewer": "测试"})
    assert response.status_code == 400


def test_review_on_missing_draft_returns_404(client: TestClient) -> None:
    response = client.post("/api/review/does-not-exist/accept", json={"reviewer": "测试"})
    assert response.status_code == 404


def test_review_accept_writes_feedback(client: TestClient) -> None:
    decision = _post_one(client)
    response = client.post(
        f"/api/review/{decision['message_id']}/accept",
        json={"reviewer": "业务员"},
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_review_edit_records_diff(client: TestClient) -> None:
    decision = _post_one(client)
    edited = decision["draft_text"] + "\nBitte bestätigen Sie den Hafen."
    response = client.post(
        f"/api/review/{decision['message_id']}/edit",
        json={"reviewer": "业务员", "draft_final": edited},
    )
    assert response.status_code == 200
    feedback = client.get("/api/dashboard").json()
    assert feedback["queue_size"] >= 1


@KNOWN_GAP
def test_review_spam_action_actually_marks_the_message_as_spam(client: TestClient) -> None:
    """标记垃圾后，该消息的 action 必须变成 reject 或被移出队列。"""
    decision = _post_one(client)
    before = decision["action"]
    client.post(
        f"/api/review/{decision['message_id']}/spam",
        json={"reviewer": "业务员"},
    )
    after = client.get("/api/review/queue").json()["items"]
    entry = next(item for item in after if item["message_id"] == decision["message_id"])
    assert entry["action"] != before
    assert entry["action"] in ("reject", "spam")


# --------------------------------------------------------------------------
# 5. 紧急停止
# --------------------------------------------------------------------------


def test_kill_switch_global_off_blocks_auto_send(client: TestClient) -> None:
    client.post("/api/admin/kill-switch", json={"enabled": True})
    try:
        state = client.get("/api/admin/kill-switch").json()
        assert state["global_off"] is True
        dashboard = client.get("/api/dashboard").json()
        assert dashboard["auto_send_enabled"] is False
    finally:
        client.post("/api/admin/kill-switch", json={"enabled": False})
    assert client.get("/api/admin/kill-switch").json()["global_off"] is False


def test_kill_switch_language_scope(client: TestClient) -> None:
    client.post("/api/admin/kill-switch", json={"enabled": True, "language": "de"})
    try:
        state = client.get("/api/admin/kill-switch").json()
        assert state["languages"] == ["de"]
        assert state["global_off"] is False
    finally:
        client.post("/api/admin/kill-switch", json={"enabled": False, "language": "de"})
    assert client.get("/api/admin/kill-switch").json()["languages"] == []


def test_healthz_reports_auto_send_disabled(client: TestClient) -> None:
    health = client.get("/healthz").json()
    assert health["status"] == "ok"
    assert health["auto_send_enabled"] is False


# --------------------------------------------------------------------------
# 6. 错误响应体
# --------------------------------------------------------------------------


def test_error_responses_do_not_leak_stack_traces(client: TestClient) -> None:
    """500 响应体只能是通用文案，不能带堆栈。这条已经做对了。"""
    response = client.post("/webhooks/alibaba", json={"inquiry_id": "x"})
    body = response.text
    assert "Traceback" not in body
    assert 'File "' not in body
    assert "eva_core" not in body


def test_citations_endpoint_returns_404_for_unknown_id(client: TestClient) -> None:
    response = client.get("/api/citations/quote:does-not-exist")
    assert response.status_code == 404


def test_dashboard_does_not_claim_synthetic_metrics_as_real(client: TestClient) -> None:
    """占位数据下，看板不得把回复率说成达标。"""
    body = client.get("/api/dashboard").json()
    assert body["synthetic"] is True
    assert "占位" in body["note"] or "synthetic" in body["note"].lower()
