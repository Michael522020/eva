"""共用夹具。"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from eva_core.agent.run import load_sample
from eva_core.agent.runtime import make_deps
from eva_core.config import Settings
from eva_core.contracts.models import CustomerFlags, CustomerHistory, CustomerProfile, LeadTier
from eva_core.seeds.load import load_seeds

ROOT = Path(__file__).resolve().parents[1]
UTC = ZoneInfo("UTC")

# --------------------------------------------------------------------------
# 测试凭据
#
# 服务在导入 apps.api.main 时就固化了配置，所以这些环境变量必须
# 在任何测试模块导入服务之前写好。
# --------------------------------------------------------------------------
WEBHOOK_SECRET = "test-webhook-secret"
API_TOKENS: dict[str, str] = {
    "tok-sales": "sales_rep",
    "tok-manager": "sales_manager",
    "tok-compliance": "compliance",
    "tok-admin": "admin",
    "tok-auditor": "auditor",
}
os.environ["ALIBABA_WEBHOOK_SECRET"] = WEBHOOK_SECRET
os.environ["EVA_API_TOKENS"] = json.dumps(API_TOKENS)
os.environ["ALLOW_UNSIGNED_WEBHOOKS"] = "false"


def sign_body(payload: dict) -> tuple[bytes, str]:
    """按渠道密钥给载荷签名，返回 (请求体字节, 签名)。"""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    signature = hmac.new(WEBHOOK_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return body, signature


def webhook_headers(body: bytes) -> dict[str, str]:
    """给定请求体字节，返回带签名的请求头。"""
    signature = hmac.new(WEBHOOK_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return {"content-type": "application/json", "x-signature": signature}


def post_webhook(client, payload: dict):
    """带签名投递一条询盘。"""
    body, _ = sign_body(payload)
    return client.post("/webhooks/alibaba", content=body, headers=webhook_headers(body))


def auth_headers(role: str = "sales_rep") -> dict[str, str]:
    """取某个角色的 Bearer 凭据。"""
    token = next(key for key, value in API_TOKENS.items() if value == role)
    return {"authorization": f"Bearer {token}"}


@pytest.fixture(scope="session")
def bundle():
    return load_seeds(ROOT, today=datetime(2026, 10, 27, tzinfo=UTC))


@pytest.fixture
def settings() -> Settings:
    return Settings(synthetic_data=True, auto_send_enabled=False, llm_api_key="", allow_unsigned_webhooks=True)


@pytest.fixture
def deps(settings: Settings):
    return make_deps(settings, load_seeds(ROOT, today=datetime(2026, 10, 27, tzinfo=UTC)))


def read_json(name: str) -> dict:
    return json.loads((ROOT / "docs" / "inbound_samples" / name).read_text(encoding="utf-8"))


def parse_sample(name: str, settings: Settings):
    return load_sample(ROOT / "docs" / "inbound_samples" / name, settings)


def make_customer(**overrides: object) -> CustomerProfile:
    payload = {
        "customer_id": "cust-1",
        "country_code": "DE",
        "tier": LeadTier.A,
        "is_new": False,
        "language_pref": "de",
        "timezone": "Europe/Berlin",
        "currency_pref": "EUR",
        "flags": CustomerFlags(),
        "history": CustomerHistory(inquiry_count=6, order_count=2),
    }
    payload.update(overrides)
    return CustomerProfile(**payload)
