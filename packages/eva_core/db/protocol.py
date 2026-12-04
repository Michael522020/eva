"""存储层协议。

`docs/CONTRACT.md` §1.4 规定：调用方**只依赖本协议**，不直接访问实现内部的集合。
内存实现与 Postgres 实现共用同一套接口——没有这一层抽象，"落库"只是把
内存字典换成 SQL 查询，调用点一个都改不动，落库反而成了摆设。
"""

from __future__ import annotations

from typing import Any, Protocol, Sequence, runtime_checkable

from eva_core.contracts.models import ReplyDecision, ReviewFeedback
from eva_core.db.repository import GuardEvent
from eva_core.identity.customer_match import KnownCustomer


@runtime_checkable
class Repository(Protocol):
    """存储层对外接口。"""

    # ---- 写入 ----

    def persist_decision(
        self,
        *,
        message_payload: dict[str, Any],
        decision: ReplyDecision,
        guard_events: Sequence[GuardEvent],
    ) -> None:
        """决策、询盘与红线事件一起落库。

        契约 P-03：决策与红线事件必须在同一事务，否则审计链断裂。
        """
        ...

    def add_feedback(self, item: ReviewFeedback) -> ReviewFeedback:
        """写一条人审反馈。契约 P-04：反馈与询盘状态变更同事务。"""
        ...

    def apply_feedback(
        self,
        item: ReviewFeedback,
        *,
        decision: ReplyDecision | None = None,
    ) -> ReviewFeedback:
        """写反馈，并同步更新这条询盘的决策状态。

        契约 R-04 / P-04：反馈与询盘状态变更必须在同一事务。
        分两次写会留下两种坏状态——
        反馈写了但状态没改，队列里永远留着已处理的件；
        状态改了但反馈没写，审动作凭空消失，没法追溯。

        `decision` 传了就同步更新动作与理由（打回、标记垃圾等）。

        **不在这里做归档**：归档是独立的显式操作（`archive_decision`）。
        标记垃圾的件要留在队列里可审计，不能顺手移出去。
        """
        ...

    def archive_decision(self, message_id: str, decision: ReplyDecision) -> None:
        """归档：移出待审队列但保留记录（契约 P-08，不做物理删除）。"""
        ...

    def record_access(self, entry: dict[str, Any]) -> None:
        """记录访问与越权审计。"""
        ...

    def add_failure(self, message_id: str, detail: str, attempts: int) -> None:
        """记录发送失败。"""
        ...

    def save_few_shot(self, item: dict[str, Any]) -> None:
        """写一条人工修正样本。"""
        ...

    def save_outbound(self, record: dict[str, Any]) -> None:
        """写一条外发记录。"""
        ...

    # ---- 查询（契约 R-02：必须分页，不允许返回全量） ----

    def get_decision(self, message_id: str) -> ReplyDecision | None: ...
    def get_message(self, message_id: str) -> dict[str, Any] | None: ...
    def list_decisions(self, *, limit: int, offset: int = 0) -> list[ReplyDecision]: ...
    def list_guard_events(self, *, limit: int) -> list[GuardEvent]: ...
    def list_feedback(self, *, limit: int) -> list[ReviewFeedback]: ...
    def list_customers(self) -> list[KnownCustomer]: ...
    def list_kb_replies(self) -> list[dict[str, str]]: ...
    def list_few_shot_pool(self, *, limit: int) -> list[dict[str, Any]]: ...
    def count_decisions(self, *, only_pending: bool = False) -> int: ...
    def count_guard_events(self) -> int: ...
    def count_access_logs(self) -> int: ...
