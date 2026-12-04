"""单次运行的依赖。用上下文传递，避免写进可序列化状态。"""

from __future__ import annotations

from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime

from eva_core.agent.llm import LLMClient
from eva_core.config import Settings
from eva_core.db.protocol import Repository
from eva_core.queue.bounded import BoundedQueue
from eva_core.queue.gate import ConcurrencyGate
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
    # 只依赖协议，不依赖具体实现（契约 R-01）。
    # 换 Postgres 实现时，调用方一行都不用改。
    repo: Repository
    profiles: dict[str, dict[str, object]]
    sanctions: dict[str, list[str]]
    llm: LLMClient
    clock: Callable[[], datetime]
    kill_switch: KillSwitch
    # 背压组件（契约 Q-01~Q-06）。
    # 闸门容量与队列容量来自配置，默认值与并发矩阵一致。
    gate: ConcurrencyGate | None = None
    queue: BoundedQueue | None = None


DEPS: ContextVar[Deps] = ContextVar("eva_deps")
