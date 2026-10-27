"""单次运行的依赖。用上下文传递，避免写进可序列化状态。"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime

from eva_core.agent.llm import LLMClient
from eva_core.config import Settings
from eva_core.db.repository import MemoryRepository
from eva_core.seeds.load import SeedBundle


@dataclass
class KillSwitch:
    global_off: bool = False
    languages: set[str] = field(default_factory=set)
    countries: set[str] = field(default_factory=set)
    sales: set[str] = field(default_factory=set)


@dataclass
class Deps:
    settings: Settings
    bundle: SeedBundle
    repo: MemoryRepository
    profiles: dict[str, dict[str, object]]
    sanctions: dict[str, list[str]]
    llm: LLMClient
    clock: Callable[[], datetime]
    kill_switch: KillSwitch


DEPS: ContextVar[Deps] = ContextVar("eva_deps")
