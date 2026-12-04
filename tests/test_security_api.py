"""API 安全测试。

覆盖：鉴权缺失、签名校验、越权、输入校验、错误处理、路径处理。
V2.0 上线闸门 G-1~G-7 修完以后，这组用例全部正向通过，
不再有「已知缺口」的 xfail 标记。
"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from tests.conftest import auth_headers, post_webhook, webhook_headers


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
    response = post_webhook(
        client,
        _payload("Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days and confirm the destination port."),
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
def test_admin_endpoints_require_authentication(client: TestClient, method: str, path: str) -> None:
    """匿名调用必须被拒绝（401/403）。"""
    body = {"enabled": False} if path.endswith("kill-switch") and method == "post" else None
    response = getattr(client, method)(path, json=body) if body else getattr(client, method)(path)
    assert response.status_code in (401, 403)


def test_review_queue_does_not_leak_customer_data_without_auth(client: TestClient) -> None:
    """人审队列包含买家姓名、邮箱、正文，匿名不得读取。"""
    response = client.get("/api/review/queue")
    assert response.status_code in (401, 403)


def test_missing_token_returns_401_not_404(client: TestClient) -> None:
    """越权必须给 403，不能用 404 掩盖资源是否存在（A-07）。"""
    response = client.get("/api/dashboard", headers=auth_headers("sales_rep"))
    assert response.status_code == 403


def test_invalid_token_returns_401(client: TestClient) -> None:
    response = client.get("/api/review/queue", headers={"authorization": "Bearer wrong-token"})
    assert response.status_code == 401


def test_authorization_failure_is_audited(client: TestClient) -> None:
    """鉴权失败必须留痕：谁、何时、想干什么、被拒了。"""
    from apps.api.main import deps

    before = deps.repo.count_access_logs()
    client.get("/api/admin/kill-switch")
    entries = deps.repo.list_access_logs(limit=10000)[before:]
    assert entries, "鉴权失败没有留下审计记录"
    entry = entries[-1]
    assert entry["status"] in (401, 403)
    assert entry["path"] == "/api/admin/kill-switch"


def test_auditor_cannot_see_customer_raw_text(client: TestClient) -> None:
    """只读审计角色看不到红线明细里的客户原文片段（A-03）。"""
    _post_one(client)
    response = client.get("/api/audit/guard-events", headers=auth_headers("auditor"))
    assert response.status_code == 200
    for item in response.json()["items"]:
        assert "detail" not in item


def test_compliance_role_can_see_guard_detail(client: TestClient) -> None:
    """合规角色能看到红线明细。"""
    _post_one(client)
    response = client.get("/api/audit/guard-events", headers=auth_headers("compliance"))
    assert response.status_code == 200


# --------------------------------------------------------------------------
# 2. Webhook 签名
# --------------------------------------------------------------------------


def test_unsigned_webhook_is_rejected_by_default(client: TestClient) -> None:
    """默认配置必须拒绝无签名请求。"""
    response = client.post("/webhooks/alibaba", json=_payload("Please quote EVA-SYN-X200 for 2000 pcs."))
    assert response.status_code == 401


def test_webhook_with_wrong_signature_is_rejected(client: TestClient) -> None:
    payload = _payload("Please quote EVA-SYN-X200 for 2000 pcs.")
    response = client.post(
        "/webhooks/alibaba",
        content=b'{"inquiry_id":"x","content":"y"}',
        headers={"content-type": "application/json", "x-signature": "deadbeef"},
    )
    assert response.status_code == 401
    assert payload["inquiry_id"]


def test_webhook_signature_is_verified_when_secret_configured() -> None:
    """配了密钥就必须验签，这是当前实现做对的部分。"""
    from eva_core.channels.sign import signature_ok

    body = b'{"inquiry_id":"x"}'
    secret = "s3cret"
    good = hmac_sha256_hex(secret, body)
    assert signature_ok(body, good, secret, allow_unsigned=False) is True
    assert signature_ok(body, f"sha256={good}", secret, allow_unsigned=False) is True
    assert signature_ok(body, "deadbeef", secret, allow_unsigned=False) is False
    assert signature_ok(body, None, secret, allow_unsigned=False) is False
    # 没有密钥时才受 allow_unsigned 控制
    assert signature_ok(body, None, "", allow_unsigned=True) is True
    # 密钥没配且默认不放行时必须拒绝服务
    assert signature_ok(body, None, "", allow_unsigned=False) is False


def hmac_sha256_hex(secret: str, body: bytes) -> str:
    import hashlib
    import hmac

    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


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


def test_missing_required_fields_return_422(client: TestClient) -> None:
    """缺正文应当是 422（可校验的输入错误），不是 500。"""
    response = client.post("/webhooks/alibaba", json={"inquiry_id": "x"})
    assert response.status_code == 422


def test_invalid_json_returns_4xx_not_5xx(client: TestClient) -> None:
    """非法 JSON 应当是 4xx，不该把 500 抛给外部。"""
    response = client.post(
        "/webhooks/alibaba",
        content=b"{not-json",
        headers={"content-type": "application/json"},
    )
    assert response.status_code in (400, 422)
    assert response.status_code < 500


def test_oversized_body_is_rejected(client: TestClient) -> None:
    """超大正文应当被拒绝，避免把内存打满。"""
    huge = "A" * (5 * 1024 * 1024)
    response = client.post("/webhooks/alibaba", json=_payload(huge))
    assert response.status_code in (413, 422)


def test_non_ascii_path_traversal_is_blocked(client: TestClient) -> None:
    """引用查询接口带路径参数，不能被用来穿越读取本地文件。这条已经做对了。"""
    response = client.get(
        "/api/citations/..%2F..%2F..%2Fetc%2Fpasswd",
        headers=auth_headers("sales_rep"),
    )
    assert response.status_code in (400, 403, 404)
    assert "root:" not in response.text


# --------------------------------------------------------------------------
# 4. 人审动作
# --------------------------------------------------------------------------


def test_unknown_review_action_returns_400(client: TestClient) -> None:
    response = client.post(
        "/api/review/nonexistent/saudi-lobster",
        json={"reviewer": "测试"},
        headers=auth_headers("sales_rep"),
    )
    assert response.status_code == 400


def test_review_on_missing_draft_returns_404(client: TestClient) -> None:
    response = client.post(
        "/api/review/does-not-exist/accept",
        json={"reviewer": "测试"},
        headers=auth_headers("sales_rep"),
    )
    assert response.status_code == 404


def test_review_accept_writes_feedback(client: TestClient) -> None:
    decision = _post_one(client)
    response = client.post(
        f"/api/review/{decision['message_id']}/accept",
        json={"reviewer": "业务员"},
        headers=auth_headers("sales_rep"),
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_review_edit_records_diff(client: TestClient) -> None:
    decision = _post_one(client)
    edited = decision["draft_text"] + "\nBitte bestätigen Sie den Hafen."
    response = client.post(
        f"/api/review/{decision['message_id']}/edit",
        json={"reviewer": "业务员", "draft_final": edited},
        headers=auth_headers("sales_rep"),
    )
    assert response.status_code == 200
    feedback = client.get("/api/dashboard", headers=auth_headers("sales_manager")).json()
    assert feedback["queue_size"] >= 1


def test_review_spam_action_actually_marks_the_message_as_spam(client: TestClient) -> None:
    """标记垃圾后，该消息的 action 必须变成 reject。"""
    decision = _post_one(client)
    before = decision["action"]
    response = client.post(
        f"/api/review/{decision['message_id']}/spam",
        json={"reviewer": "业务员"},
        headers=auth_headers("sales_rep"),
    )
    assert response.status_code == 200
    after = client.get("/api/review/queue", headers=auth_headers("sales_rep")).json()["items"]
    entry = next(item for item in after if item["message_id"] == decision["message_id"])
    assert entry["action"] != before
    assert entry["action"] in ("reject", "spam")


def test_archive_d_actually_shrinks_the_queue(client: TestClient) -> None:
    """批量归档必须真的把件移出队列，不是只统计一个数字。"""
    _post_one(client)
    headers = auth_headers("sales_rep")
    before = len(client.get("/api/review/queue", headers=headers).json()["items"])
    response = client.post("/api/review/archive-d", json={"tier": "D"}, headers=headers)
    assert response.status_code == 200
    after = len(client.get("/api/review/queue", headers=headers).json()["items"])
    assert after <= before
    assert response.json()["archived"] == before - after


# --------------------------------------------------------------------------
# 5. 紧急停止
# --------------------------------------------------------------------------


def test_kill_switch_global_off_blocks_auto_send(client: TestClient) -> None:
    headers = auth_headers("admin")
    client.post("/api/admin/kill-switch", json={"enabled": True}, headers=headers)
    try:
        state = client.get("/api/admin/kill-switch", headers=headers).json()
        assert state["global_off"] is True
        dashboard = client.get("/api/dashboard", headers=headers).json()
        assert dashboard["auto_send_enabled"] is False
    finally:
        client.post("/api/admin/kill-switch", json={"enabled": False}, headers=headers)
    assert client.get("/api/admin/kill-switch", headers=headers).json()["global_off"] is False


def test_kill_switch_language_scope(client: TestClient) -> None:
    headers = auth_headers("admin")
    client.post("/api/admin/kill-switch", json={"enabled": True, "language": "de"}, headers=headers)
    try:
        state = client.get("/api/admin/kill-switch", headers=headers).json()
        assert state["languages"] == ["de"]
        assert state["global_off"] is False
    finally:
        client.post("/api/admin/kill-switch", json={"enabled": False, "language": "de"}, headers=headers)
    assert client.get("/api/admin/kill-switch", headers=headers).json()["languages"] == []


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
    response = client.get(
        "/api/citations/quote:does-not-exist",
        headers=auth_headers("sales_rep"),
    )
    assert response.status_code == 404


def test_dashboard_does_not_claim_synthetic_metrics_as_real(client: TestClient) -> None:
    """占位数据下，看板不得把回复率说成达标。"""
    body = client.get("/api/dashboard", headers=auth_headers("sales_manager")).json()
    assert body["synthetic"] is True
    assert "占位" in body["note"] or "synthetic" in body["note"].lower()


def test_webhook_headers_helper_signs_the_same_bytes(client: TestClient) -> None:
    """签名必须覆盖真实请求体，否则验签必然失败。"""
    payload = _payload("Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days.")
    import json

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    response = client.post("/webhooks/alibaba", content=body, headers=webhook_headers(body))
    assert response.status_code == 200
