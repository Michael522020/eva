"""组装依赖并跑通一条消息。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from eva_core.agent.deps import DEPS, Deps, KillSwitch
from eva_core.agent.fallback import fallback_draft
from eva_core.agent.graph_cache import get_graph
from eva_core.agent.llm import build_llm
from eva_core.config import Settings, load_settings
from eva_core.contracts.models import Action, InboundMessage, Intent, LeadTier, ReplyDecision
from eva_core.db.protocol import Repository
from eva_core.db.repository import MemoryRepository
from eva_core.identity.timezones import language_for_country
from eva_core.ingest.spam import assess_spam
from eva_core.logging import configure_logging, get_logger
from eva_core.queue.bounded import BoundedQueue
from eva_core.queue.gate import ConcurrencyGate
from eva_core.seeds.load import SeedBundle, load_sanctions, load_seeds

log = get_logger("eva.runtime")

UTC = ZoneInfo("UTC")


def load_profiles(root: Path | None = None) -> dict[str, dict[str, object]]:
    from eva_core.seeds.load import repo_root

    path = (root or repo_root()) / "data" / "culture_profiles.yaml"
    loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    return {str(key): value for key, value in loaded.items()}


def make_deps(
    settings: Settings | None = None,
    bundle: SeedBundle | None = None,
    repo: Repository | None = None,
    clock=None,
) -> Deps:
    settings = settings or load_settings()
    bundle = bundle or load_seeds()
    return Deps(
        settings=settings,
        bundle=bundle,
        repo=repo or build_repository(settings),
        profiles=load_profiles(),
        sanctions=load_sanctions(),
        llm=build_llm(settings.llm_api_key, settings.llm_base_url, settings.triage_model),
        clock=clock or (lambda: datetime.now(UTC)),
        kill_switch=KillSwitch(),
        gate=ConcurrencyGate(settings.max_concurrent_messages, wait_seconds=settings.queue_wait_seconds),
        queue=BoundedQueue(settings.queue_maxsize),
    )


def build_repository(settings: Settings) -> Repository:
    """按配置装配仓储。

    `EVA_REPOSITORY=postgres` 而数据库不可达时**直接抛异常**，
    进程启动失败（契约 R-07）。绝不能静默退回内存仓储——
    那会让运维以为在落库，实际数据全在进程内存里，重启即丢。
    """
    backend = settings.repository_backend.strip().lower()
    if backend == "memory":
        return MemoryRepository()
    if backend == "postgres":
        from eva_core.db.postgres_repository import PostgresRepository

        log.info("装配 Postgres 仓储", pool_size=settings.db_pool_size)
        return PostgresRepository.from_url(
            settings.database_url,
            pool_size=settings.db_pool_size,
            timeout=settings.db_connect_timeout,
        )
    raise ValueError(
        f"未知的仓储实现：{settings.repository_backend!r}，只支持 memory 与 postgres"
    )


def run_message(message: InboundMessage, deps: Deps | None = None) -> ReplyDecision:
    configure_logging()
    deps = deps or make_deps()
    token = DEPS.set(deps)
    result: dict[str, object] = {}
    failure: Exception | None = None
    try:
        spam = assess_spam(
            email=message.sender.email,
            company=message.sender.company,
            body=message.body_text,
            attachment_count=len(message.attachments),
            blacklist_domains=set(),
            blacklist_emails=set(),
        )
        graph = get_graph()
        result = graph.invoke(
            {
                "message": message,
                "spam_d": spam.is_d,
                "bec_risk": spam.bec_risk,
                "blacklist_hit": spam.blacklist_hit,
            }
        )
    except Exception as exc:
        # 链路级兜底：模型、时钟或图编译出问题时，不能把 500 抛给渠道。
        # 降级成一条不含承诺的兜底草稿，并强制转人工。
        log.error("处理链路异常，转兜底草稿", error=type(exc).__name__)
        failure = exc
    finally:
        DEPS.reset(token)
    if failure is not None:
        return degraded_decision(message, deps, failure)
    decision = result["decision"]
    assert isinstance(decision, ReplyDecision)
    return decision


def degraded_decision(message: InboundMessage, deps: Deps, error: Exception) -> ReplyDecision:
    """兜底决策：有草稿、转人工、带降级标记，绝不自动发送。"""
    language = _safe_language(message)
    return ReplyDecision(
        message_id=message.message_id,
        action=Action.review,
        language=language,
        draft_text=fallback_draft(language),
        confidence=0.0,
        reason=f"处理链路异常，已转人工：{type(error).__name__}",
        citations=[],
        missing_info=["degraded_pipeline"],
        risk_flags=[f"degraded:pipeline:{type(error).__name__}"],
        intent=Intent.non_business,
        tier=LeadTier.C,
        score_reasons=["处理链路异常，使用兜底草稿"],
        prompt_version=deps.settings.prompt_version,
        model_name="fallback",
        synthetic=message.synthetic or deps.bundle.synthetic,
    )


def _safe_language(message: InboundMessage) -> str:
    """按国家推语言，推不出来就用英文。"""
    try:
        return language_for_country(message.sender.country_code) or "en"
    except Exception:
        return "en"
