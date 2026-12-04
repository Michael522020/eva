"""进程内仓库。测试和未连接数据库时使用。"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from eva_core.contracts.models import ReplyDecision, ReviewFeedback
from eva_core.identity.customer_match import KnownCustomer

UTC = ZoneInfo("UTC")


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

    def save_message(self, payload: dict[str, Any]) -> None:
        self.messages[str(payload["message_id"])] = payload

    def save_decision(self, decision: ReplyDecision) -> None:
        self.decisions[decision.message_id] = decision

    def add_guard_event(self, event: GuardEvent) -> None:
        self.guard_events.append(event)

    def add_feedback(self, item: ReviewFeedback) -> ReviewFeedback:
        seq = next(self._feedback_counter)
        stored = item.model_copy(update={"id": seq})
        self.feedback.append(stored)
        return stored

    def archive_decision(self, message_id: str, decision: ReplyDecision) -> None:
        """把已归档的决策移出队列，单独留存以便审计。"""
        self.decisions.pop(message_id, None)
        self.archived_decisions.append(decision)

    def record_access(self, entry: dict[str, Any]) -> None:
        """记录访问与越权审计。"""
        self.access_logs.append(entry)

    def add_failure(self, message_id: str, detail: str, attempts: int) -> None:
        self.outbound_failures.append(
            {
                "message_id": message_id,
                "detail": detail,
                "attempts": attempts,
                "created_at": datetime.now(UTC).isoformat(),
            }
        )
