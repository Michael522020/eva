"""共用夹具。"""

from __future__ import annotations

import json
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
