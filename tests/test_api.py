import uuid

from fastapi.testclient import TestClient

from apps.api.main import app
from eva_core.agent.feedback_loop import build_weekly_report
from eva_core.contracts.models import ReviewFeedback
from datetime import datetime
from zoneinfo import ZoneInfo
from tests.conftest import auth_headers, post_webhook

UTC = ZoneInfo("UTC")


def test_health_and_duplicate_webhook() -> None:
    client = TestClient(app)
    health = client.get("/healthz")
    assert health.status_code == 200
    assert health.json()["synthetic_data"] is True
    assert health.json()["auto_send_enabled"] is False
    token = uuid.uuid4().hex
    payload = {
        "synthetic": True,
        "inquiry_id": f"SYN-API-DUP-{token}",
        "thread_id": f"thread-api-{token}",
        "sent_time": "2026-10-27T12:14:00Z",
        "buyer_name": "Alex Example",
        "buyer_email": "alex.api@example.com",
        "buyer_company": "Example Imports LLC",
        "buyer_country": "US",
        "subject": "Quotation",
        "content": "Hello, this is Alex Example from Example Imports LLC. Please quote model EVA-SYN-X200 for 2000 pcs, delivery in 30 days, FOB. We need the unit price and the MOQ. Thank you for the warehouse project details and the certificate question.",
    }
    first = post_webhook(client, payload)
    second = post_webhook(client, payload)
    assert first.status_code == 200
    body = first.json()
    assert body.get("duplicate") is not True
    assert "12.80" in first.json()["draft_text"]
    assert second.json() == {"duplicate": True}


def test_unsigned_webhook_is_rejected() -> None:
    """没有签名的接入请求必须被拒绝。"""
    client = TestClient(app)
    payload = {
        "synthetic": True,
        "inquiry_id": f"SYN-API-UNSIGNED-{uuid.uuid4().hex}",
        "thread_id": f"thread-unsigned-{uuid.uuid4().hex}",
        "sent_time": "2026-10-27T12:14:00Z",
        "buyer_name": "Alex Example",
        "buyer_email": "alex.api@example.com",
        "buyer_company": "Example Imports LLC",
        "buyer_country": "US",
        "content": "Please quote model EVA-SYN-X200 for 2000 pcs, FOB.",
    }
    response = client.post("/webhooks/alibaba", json=payload)
    assert response.status_code == 401


def test_kill_switch() -> None:
    client = TestClient(app)
    headers = auth_headers("admin")
    turned_on = client.post("/api/admin/kill-switch", json={"enabled": True}, headers=headers)
    assert turned_on.json()["global_off"] is True
    state = client.get("/api/admin/kill-switch", headers=headers)
    assert state.json()["global_off"] is True
    client.post("/api/admin/kill-switch", json={"enabled": False}, headers=headers)


def test_weekly_report_lists_top_reasons() -> None:
    from eva_core.db.repository import MemoryRepository

    repo = MemoryRepository()
    for reason in ("语气不当", "语气不当", "敬语错误"):
        repo.add_feedback(
            ReviewFeedback(
                message_id="m",
                reviewer="测试员",
                action="escalate",
                draft_original="原文",
                draft_final=None,
                reject_reason=reason,
                language="de",
                intent="price",
                prompt_version="v",
                created_at=datetime(2026, 10, 27, tzinfo=UTC),
            )
        )
    repo.add_feedback(
        ReviewFeedback(
            message_id="m2",
            reviewer="测试员",
            action="edit",
            draft_original="短",
            draft_final="Please confirm the destination port for EVA-SYN-X200. This is the only next step, and the cited price stays on the quote row without any extra promise.",
            reject_reason=None,
            language="en",
            intent="spec",
            prompt_version="v",
            created_at=datetime(2026, 10, 27, tzinfo=UTC),
        )
    )
    report = build_weekly_report(repo, now=datetime(2026, 10, 27, tzinfo=UTC))
    assert report["top3"][0]["reason"] == "语气不当"
    assert report["few_shot_added"] == 1
    assert report["suggestions"]
