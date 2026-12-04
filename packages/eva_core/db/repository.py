"""进程内仓库。

实现 `eva_core.db.protocol.Repository`。测试与未连接数据库时使用。

**调用方只应通过 `Repository` 协议访问本类**（`docs/CONTRACT.md` §1.4 R-01）。
下面的集合字段是本实现的内部存储，不是对外接口。
"""

from __future__ import annotations

import itertools
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from eva_core.contracts.models import ReplyDecision, ReviewFeedback
from eva_core.identity.customer_match import KnownCustomer

UTC = ZoneInfo("UTC")

# 列表类查询的默认上限。契约 R-02：查询必须分页，不允许返回全量。
DEFAULT_PAGE_SIZE = 200
MAX_PAGE_SIZE = 1000


@dataclass
class GuardEvent:
    message_id: str
    flag: str
    detail: str
    prompt_version: str
    model: str
    created_at: datetime


@dataclass
class MemoryRepository:
    """进程内仓储实现。

    只用于测试与本地联调。生产走 `PostgresRepository`——进程重启后
    内存里的东西全没了，审计链随之断裂（缺陷 D-13）。
    """

    messages: dict[str, dict[str, Any]] = field(default_factory=dict)
    decisions: dict[str, ReplyDecision] = field(default_factory=dict)
    guard_events: list[GuardEvent] = field(default_factory=list)
    feedback: list[ReviewFeedback] = field(default_factory=list)
    few_shot_pool: list[dict[str, Any]] = field(default_factory=list)
    kb_replies: list[dict[str, str]] = field(default_factory=list)
    outbound_failures: list[dict[str, Any]] = field(default_factory=list)
    outbox: list[dict[str, Any]] = field(default_factory=list)
    customers: list[KnownCustomer] = field(default_factory=list)
    archived_decisions: list[ReplyDecision] = field(default_factory=list)
    access_logs: list[dict[str, Any]] = field(default_factory=list)
    # 反馈序号用计数器分配：itertools.count 的 next() 是单步原子操作，
    # 「取号 + 自增」不可分割，并发写反馈不会再撞号。
    _feedback_counter: Any = field(default_factory=lambda: itertools.count(1))
    # 写操作的互斥锁：persist_decision 要把询盘、决策、红线事件一起写入，
    # 中途被切换会让三者的状态对不上。
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------

    def persist_decision(
        self,
        *,
        message_payload: dict[str, Any],
        decision: ReplyDecision,
        guard_events: tuple[GuardEvent, ...] | list[GuardEvent] = (),
    ) -> None:
        """询盘、决策、红线事件一起写入。

        契约 P-03 要求三者在同一事务。内存实现没有事务，但用同一把锁
        临界区保证不会读到"决策已写、红线未写"的中间态。
        """
        with self._lock:
            self.save_message(message_payload)
            self.save_decision(decision)
            for event in guard_events:
                self.add_guard_event(event)

    def save_message(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self.messages[str(payload["message_id"])] = payload

    def save_decision(self, decision: ReplyDecision) -> None:
        with self._lock:
            self.decisions[decision.message_id] = decision

    def add_guard_event(self, event: GuardEvent) -> None:
        with self._lock:
            self.guard_events.append(event)

    def add_feedback(self, item: ReviewFeedback) -> ReviewFeedback:
        """写一条人审反馈。

        这里**不加锁**：反馈序号由 `itertools.count` 分配，`next()` 是单步原子操作，
        「取号 + 自增」不可分割，并发写反馈不会撞号；`list.append` 本身也是原子的。
        加锁反而会把并发写反馈串行化，还会让并发测试的对齐锚点落进临界区
        （锚点必须在临界区之外，否则持锁线程等 barrier、其他线程卡锁）。
        """
        seq = next(self._feedback_counter)
        stored = item.model_copy(update={"id": seq})
        self.feedback.append(stored)
        return stored

    def apply_feedback(
        self,
        item: ReviewFeedback,
        *,
        decision: ReplyDecision | None = None,
    ) -> ReviewFeedback:
        """写反馈并同步更新这条询盘的决策状态（契约 R-04 / P-04）。

        内存实现没有事务，但用同一把锁的临界区保证两件事一起生效：
        反馈写入与决策状态更新。中间态不会被读到。

        归档不在这里做：归档是独立的显式操作（`archive_decision`），
        标记垃圾的件要留在队列里可审计，不能顺手移出去。
        """
        seq = next(self._feedback_counter)
        stored = item.model_copy(update={"id": seq})
        with self._lock:
            self.feedback.append(stored)
            if decision is not None:
                self.decisions[decision.message_id] = decision
        return stored

    def archive_decision(self, message_id: str, decision: ReplyDecision) -> None:
        """把已归档的决策移出队列，单独留存以便审计（契约 P-08，不做物理删除）。"""
        with self._lock:
            self.decisions.pop(message_id, None)
            self.archived_decisions.append(decision)

    def record_access(self, entry: dict[str, Any]) -> None:
        """记录访问与越权审计。"""
        with self._lock:
            self.access_logs.append(entry)

    def add_failure(self, message_id: str, detail: str, attempts: int) -> None:
        with self._lock:
            self.outbound_failures.append(
                {
                    "message_id": message_id,
                    "detail": detail,
                    "attempts": attempts,
                    "created_at": datetime.now(UTC).isoformat(),
                }
            )

    def save_few_shot(self, item: dict[str, Any]) -> None:
        with self._lock:
            self.few_shot_pool.append(item)

    def save_outbound(self, record: dict[str, Any]) -> None:
        with self._lock:
            self.outbox.append(record)

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------

    def get_decision(self, message_id: str) -> ReplyDecision | None:
        with self._lock:
            return self.decisions.get(message_id)

    def get_message(self, message_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self.messages.get(message_id)

    def list_decisions(self, *, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0) -> list[ReplyDecision]:
        limit = _clamp_page(limit)
        with self._lock:
            items = list(self.decisions.values())
        return items[offset : offset + limit]

    def list_guard_events(self, *, limit: int = DEFAULT_PAGE_SIZE) -> list[GuardEvent]:
        limit = _clamp_page(limit)
        with self._lock:
            return list(self.guard_events[:limit])

    def list_feedback(self, *, limit: int = DEFAULT_PAGE_SIZE) -> list[ReviewFeedback]:
        limit = _clamp_page(limit)
        with self._lock:
            return list(self.feedback[:limit])

    def list_customers(self) -> list[KnownCustomer]:
        with self._lock:
            return list(self.customers)

    def list_kb_replies(self) -> list[dict[str, str]]:
        with self._lock:
            return list(self.kb_replies)

    def list_few_shot_pool(self, *, limit: int = DEFAULT_PAGE_SIZE) -> list[dict[str, Any]]:
        limit = _clamp_page(limit)
        with self._lock:
            return list(self.few_shot_pool[:limit])

    def list_access_logs(self, *, limit: int = DEFAULT_PAGE_SIZE) -> list[dict[str, Any]]:
        limit = _clamp_page(limit)
        with self._lock:
            return list(self.access_logs[:limit])

    def count_decisions(self, *, only_pending: bool = False) -> int:
        with self._lock:
            if only_pending:
                return len(self.decisions)
            return len(self.decisions) + len(self.archived_decisions)

    def count_guard_events(self) -> int:
        with self._lock:
            return len(self.guard_events)

    def count_access_logs(self) -> int:
        with self._lock:
            return len(self.access_logs)


def _clamp_page(limit: int) -> int:
    """页大小夹在 1 与 MAX_PAGE_SIZE 之间。"""
    return max(1, min(int(limit), MAX_PAGE_SIZE))
