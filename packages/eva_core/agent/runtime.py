"""组装依赖并跑通一条消息。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from eva_core.agent.deps import DEPS, Deps, KillSwitch
from eva_core.agent.graph import build_graph
from eva_core.agent.llm import build_llm
from eva_core.config import Settings, load_settings
from eva_core.contracts.models import InboundMessage, ReplyDecision
from eva_core.db.repository import MemoryRepository
from eva_core.ingest.spam import assess_spam
from eva_core.logging import configure_logging
from eva_core.seeds.load import SeedBundle, load_sanctions, load_seeds

UTC = ZoneInfo("UTC")


def load_profiles(root: Path | None = None) -> dict[str, dict[str, object]]:
    from eva_core.seeds.load import repo_root

    path = (root or repo_root()) / "data" / "culture_profiles.yaml"
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {str(key): value for key, value in loaded.items()}


def make_deps(
    settings: Settings | None = None,
    bundle: SeedBundle | None = None,
    repo: MemoryRepository | None = None,
    clock=None,
) -> Deps:
    settings = settings or load_settings()
    bundle = bundle or load_seeds()
    return Deps(
        settings=settings,
        bundle=bundle,
        repo=repo or MemoryRepository(),
        profiles=load_profiles(),
        sanctions=load_sanctions(),
        llm=build_llm(settings.llm_api_key, settings.llm_base_url, settings.triage_model),
        clock=clock or (lambda: datetime.now(UTC)),
        kill_switch=KillSwitch(),
    )


def run_message(message: InboundMessage, deps: Deps | None = None) -> ReplyDecision:
    configure_logging()
    deps = deps or make_deps()
    spam = assess_spam(
        email=message.sender.email,
        company=message.sender.company,
        body=message.body_text,
        attachment_count=len(message.attachments),
        blacklist_domains=set(),
        blacklist_emails=set(),
    )
    token = DEPS.set(deps)
    try:
        graph = build_graph()
        result = graph.invoke(
            {
                "message": message,
                "spam_d": spam.is_d,
                "bec_risk": spam.bec_risk,
                "blacklist_hit": spam.blacklist_hit,
            }
        )
    finally:
        DEPS.reset(token)
    decision = result["decision"]
    assert isinstance(decision, ReplyDecision)
    return decision
