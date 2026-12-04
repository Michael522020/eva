"""Postgres 仓储实现。

实现 `eva_core.db.protocol.Repository`。这是"落库"的真正落点——
进程重启后询盘、草稿、反馈、审计全部还在（缺陷 D-13）。

三条硬约束（`docs/CONTRACT.md` §1.4）：
- R-03 决策与红线事件必须同事务
- R-04 反馈与询盘状态变更必须同事务
- R-06 写入失败必须向上抛出，**禁止**返回"成功但没写进去"
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from eva_core.contracts.models import ReplyDecision, ReviewFeedback
from eva_core.db.repository import DEFAULT_PAGE_SIZE, GuardEvent, _clamp_page
from eva_core.identity.customer_match import KnownCustomer
from eva_core.logging import get_logger

log = get_logger("eva.postgres.repo")

UTC = ZoneInfo("UTC")

# 连接池上限，与 `docs/CONTRACT.md` §2.2「数据库连接 20」一致。
DEFAULT_POOL_SIZE = 20
DEFAULT_CONNECT_TIMEOUT = 5


class PostgresRepository:
    """Postgres 仓储。

    用 ``psycopg_pool`` 管理连接池，每个操作借一条连接独占使用，
    归还前保证事务已提交或已回滚。
    """

    def __init__(self, pool: Any, *, timeout: float = DEFAULT_CONNECT_TIMEOUT) -> None:
        self._pool = pool
        self._timeout = timeout

    # ------------------------------------------------------------------
    # 连接与迁移
    # ------------------------------------------------------------------

    @classmethod
    def from_url(cls, database_url: str, *, pool_size: int = DEFAULT_POOL_SIZE,
                 timeout: float = DEFAULT_CONNECT_TIMEOUT) -> "PostgresRepository":
        """按连接串建池并返回仓储。

        连接失败**直接抛出**，不降级到内存实现（契约 R-07）。
        """
        from psycopg_pool import ConnectionPool

        pool = ConnectionPool(
            conninfo=database_url,
            min_size=1,
            max_size=max(1, pool_size),
            timeout=timeout,
            open=True,
            # 连接不可用时立刻报错，不排队等——否则启动会卡住，
            # 运维看不出来到底是数据库没起来还是应用有 bug。
            check=ConnectionPool.check_connection,
        )
        pool.wait(timeout=timeout)
        repo = cls(pool, timeout=timeout)
        repo.migrate()
        return repo

    def migrate(self) -> None:
        """建表。可重复执行（全部 `IF NOT EXISTS`）。"""
        from eva_core.db.postgres import apply_schema

        with self._pool.connection() as conn:
            apply_schema(conn)
        log.info("数据库结构已就绪")

    def close(self) -> None:
        """关闭连接池。"""
        self._pool.close()

    def truncate_all(self) -> None:
        """清空运行期产生的业务数据。

        **仅供集成测试与压测使用**，生产路径不调用。
        集成测试与压测共用同一个数据库实例，不清表的话上一轮写的数据
        会漏进下一轮的计数断言——`rows_in_database` 会虚高，验收口径就废了。

        注意：**不清种子表**（products / quote_rules / certifications）。
        那些是 `migrate()` 建表后由 `import_bundle()` 灌入的基准数据，
        清掉会让报价检索拿不到规则，把"对比内存曲线"变成"对比空库与空库"。
        """
        tables = [
            "audit_logs",
            "idempotency_keys",
            "outbound_messages",
            "outbound_failures",
            "few_shot_pool",
            "review_feedback",
            "guard_events",
            "reply_decisions",
            "inbound_messages",
        ]
        statement = (
            "TRUNCATE TABLE " + ", ".join(tables) + " RESTART IDENTITY CASCADE"
        )
        with self._pool.connection() as conn:
            conn.execute(statement)
            conn.commit()

    # ------------------------------------------------------------------
    # 写入
    # ------------------------------------------------------------------

    def persist_decision(
        self,
        *,
        message_payload: dict[str, Any],
        decision: ReplyDecision,
        guard_events: Sequence[GuardEvent] = (),
    ) -> None:
        """询盘、决策、红线事件在同一事务内写入（契约 R-03 / P-03）。"""
        message_id = str(message_payload.get("message_id") or decision.message_id)
        # 调用方传错 ID 时立刻报错。放任下去会撞外键约束，
        # 报出来的是数据库内部错误，排查成本高得多。
        if decision.message_id != message_id:
            raise ValueError(
                f"询盘 ID 与决策 ID 不一致：message_payload={message_id}，decision={decision.message_id}"
            )
        with self._pool.connection() as conn:
            with conn.transaction():
                self._upsert_message(conn, message_id, message_payload)
                self._upsert_decision(conn, decision)
                for event in guard_events:
                    self._insert_guard_event(conn, event)

    def _upsert_message(self, conn: Any, message_id: str, payload: dict[str, Any]) -> None:
        """写入入站消息。同一条重复写入时更新载荷，不新增行。"""
        conn.execute(
            """
            INSERT INTO inbound_messages (message_id, channel, channel_msg_id, received_at, payload)
            VALUES (%s, %s, %s, now(), %s::jsonb)
            ON CONFLICT (message_id) DO UPDATE SET payload = EXCLUDED.payload
            """,
            (
                message_id,
                str(payload.get("channel") or "unknown"),
                str(payload.get("channel_msg_id") or message_id),
                json.dumps(payload, ensure_ascii=False, default=str),
            ),
        )

    def _upsert_decision(self, conn: Any, decision: ReplyDecision) -> None:
        """写入决策。同一条询盘的决策覆盖写，归档标记清空（重新处理即重新待审）。"""
        conn.execute(
            """
            INSERT INTO reply_decisions (message_id, action, payload, created_at, archived_at)
            VALUES (%s, %s, %s::jsonb, now(), NULL)
            ON CONFLICT (message_id) DO UPDATE
              SET action = EXCLUDED.action,
                  payload = EXCLUDED.payload,
                  archived_at = NULL
            """,
            (
                decision.message_id,
                decision.action.value,
                decision.model_dump_json(),
            ),
        )

    def _insert_guard_event(self, conn: Any, event: GuardEvent) -> None:
        conn.execute(
            """
            INSERT INTO guard_events (message_id, flag, detail, prompt_version, model, created_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                event.message_id,
                event.flag,
                event.detail,
                event.prompt_version,
                event.model,
                event.created_at,
            ),
        )

    def add_feedback(self, item: ReviewFeedback) -> ReviewFeedback:
        """写反馈。序号由数据库自增列分配。"""
        with self._pool.connection() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    INSERT INTO review_feedback
                      (message_id, reviewer, action, draft_original, draft_final,
                       edit_diff, reject_reason, language, intent, prompt_version, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        item.message_id,
                        item.reviewer,
                        item.action,
                        item.draft_original,
                        item.draft_final,
                        item.edit_diff,
                        item.reject_reason,
                        item.language,
                        item.intent,
                        item.prompt_version,
                        item.created_at,
                    ),
                ).fetchone()
                return item.model_copy(update={"id": int(row[0])})

    def apply_feedback(
        self,
        item: ReviewFeedback,
        *,
        decision: ReplyDecision | None = None,
    ) -> ReviewFeedback:
        """反馈与决策状态变更同事务（契约 R-04 / P-04）。

        两件事放在一个事务里：写反馈、更新决策。
        分开写会留下两种坏状态——
        反馈写了状态没改，待审队列里永远留着已处理的件；
        状态改了反馈没写，审动作凭空消失，没法追溯。

        归档不在这里做：归档是独立的显式操作。标记垃圾的件
        要留在队列里可审计，不能顺手移出去。
        """
        with self._pool.connection() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    INSERT INTO review_feedback
                      (message_id, reviewer, action, draft_original, draft_final,
                       edit_diff, reject_reason, language, intent, prompt_version, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        item.message_id,
                        item.reviewer,
                        item.action,
                        item.draft_original,
                        item.draft_final,
                        item.edit_diff,
                        item.reject_reason,
                        item.language,
                        item.intent,
                        item.prompt_version,
                        item.created_at,
                    ),
                ).fetchone()
                if decision is not None:
                    conn.execute(
                        """
                        UPDATE reply_decisions
                           SET action = %s, payload = %s::jsonb
                         WHERE message_id = %s
                        """,
                        (
                            decision.action.value,
                            decision.model_dump_json(),
                            decision.message_id,
                        ),
                    )
                return item.model_copy(update={"id": int(row[0])})

    def archive_decision(self, message_id: str, decision: ReplyDecision) -> None:
        """归档：置 `archived_at` 而不是物理删除（契约 P-08）。"""
        with self._pool.connection() as conn:
            with conn.transaction():
                conn.execute(
                    "UPDATE reply_decisions SET archived_at = now() WHERE message_id = %s",
                    (message_id,),
                )

    def record_access(self, entry: dict[str, Any]) -> None:
        """写访问审计。"""
        with self._pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO audit_logs (at, subject, role, method, path, permission, status, detail)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    entry.get("at") or datetime.now(UTC).isoformat(),
                    entry.get("subject") or "anonymous",
                    entry.get("role") or "",
                    entry.get("method") or "",
                    entry.get("path") or "",
                    entry.get("permission") or "",
                    int(entry.get("status") or 0),
                    entry.get("detail") or "",
                ),
            )

    def add_failure(self, message_id: str, detail: str, attempts: int) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO outbound_failures (message_id, detail, attempts, created_at)
                VALUES (%s, %s, %s, now())
                """,
                (message_id, detail, attempts),
            )

    def save_few_shot(self, item: dict[str, Any]) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO few_shot_pool
                  (language, intent, tier, input_summary, draft_final, reviewer,
                   quality_score, prompt_version, created_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
                """,
                (
                    item.get("language", ""),
                    item.get("intent", ""),
                    item.get("tier", "B"),
                    item.get("input_summary", ""),
                    item.get("draft_final", ""),
                    item.get("reviewer", ""),
                    float(item.get("quality_score") or 0),
                    item.get("prompt_version", ""),
                ),
            )

    def save_outbound(self, record: dict[str, Any]) -> None:
        with self._pool.connection() as conn:
            conn.execute(
                """
                INSERT INTO outbound_messages
                  (message_id, channel, body, status, created_at)
                VALUES (%s, %s, %s, %s, now())
                """,
                (
                    record.get("message_id", ""),
                    record.get("channel", ""),
                    record.get("body", ""),
                    record.get("status", "QUEUED"),
                ),
            )

    # ------------------------------------------------------------------
    # 幂等键（契约 P-01：数据库层唯一约束兜底）
    # ------------------------------------------------------------------

    def claim_idempotency_key(self, key: str, *, ttl_seconds: int = 86400) -> bool:
        """认领一个幂等键。

        数据库主键唯一约束是最终防线：同一条询盘即使绕过进程内判定，
        也无法重复入库。返回 True 表示本次认领成功。
        """
        with self._pool.connection() as conn:
            with conn.transaction():
                row = conn.execute(
                    """
                    INSERT INTO idempotency_keys (key, created_at, expires_at)
                    VALUES (%s, now(), now() + make_interval(secs => %s))
                    ON CONFLICT (key) DO NOTHING
                    RETURNING key
                    """,
                    (key, int(ttl_seconds)),
                ).fetchone()
                return row is not None

    def release_idempotency_key(self, key: str) -> None:
        """释放幂等键。处理失败时调用，让渠道能重投。"""
        with self._pool.connection() as conn:
            conn.execute("DELETE FROM idempotency_keys WHERE key = %s", (key,))

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------

    def get_decision(self, message_id: str) -> ReplyDecision | None:
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT payload FROM reply_decisions WHERE message_id = %s",
                (message_id,),
            ).fetchone()
        return _decision_from_row(row)

    def get_message(self, message_id: str) -> dict[str, Any] | None:
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT payload FROM inbound_messages WHERE message_id = %s",
                (message_id,),
            ).fetchone()
        if row is None:
            return None
        return dict(row[0]) if isinstance(row[0], dict) else json.loads(row[0])

    def list_decisions(self, *, limit: int = DEFAULT_PAGE_SIZE, offset: int = 0) -> list[ReplyDecision]:
        limit = _clamp_page(limit)
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT payload FROM reply_decisions
                WHERE archived_at IS NULL
                ORDER BY created_at, message_id
                LIMIT %s OFFSET %s
                """,
                (limit, offset),
            ).fetchall()
        return [d for d in (_decision_from_row(row) for row in rows) if d is not None]

    def list_guard_events(self, *, limit: int = DEFAULT_PAGE_SIZE) -> list[GuardEvent]:
        limit = _clamp_page(limit)
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT message_id, flag, detail, prompt_version, model, created_at
                FROM guard_events ORDER BY id LIMIT %s
                """,
                (limit,),
            ).fetchall()
        return [
            GuardEvent(
                message_id=row[0],
                flag=row[1],
                detail=row[2],
                prompt_version=row[3],
                model=row[4],
                created_at=row[5],
            )
            for row in rows
        ]

    def list_feedback(self, *, limit: int = DEFAULT_PAGE_SIZE) -> list[ReviewFeedback]:
        limit = _clamp_page(limit)
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, message_id, reviewer, action, draft_original, draft_final,
                       edit_diff, reject_reason, language, intent, prompt_version, created_at
                FROM review_feedback ORDER BY id LIMIT %s
                """,
                (limit,),
            ).fetchall()
        return [
            ReviewFeedback(
                id=row[0],
                message_id=row[1],
                reviewer=row[2],
                action=row[3],
                draft_original=row[4],
                draft_final=row[5],
                edit_diff=row[6],
                reject_reason=row[7],
                language=row[8],
                intent=row[9],
                prompt_version=row[10],
                created_at=row[11],
            )
            for row in rows
        ]

    def list_customers(self) -> list[KnownCustomer]:
        with self._pool.connection() as conn:
            rows = conn.execute("SELECT payload FROM customers ORDER BY customer_id").fetchall()
        customers: list[KnownCustomer] = []
        for row in rows:
            payload = row[0] if isinstance(row[0], dict) else json.loads(row[0])
            try:
                customers.append(KnownCustomer.model_validate(payload))
            except Exception:
                # 客户档案结构不匹配时跳过，不让一条脏数据打断整个列表
                log.warning("客户档案结构不匹配，已跳过", customer_id=payload.get("customer_id"))
        return customers

    def list_kb_replies(self) -> list[dict[str, str]]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT language, intent, tier, body FROM kb_replies ORDER BY id"
            ).fetchall()
        return [
            {"language": row[0], "intent": row[1], "tier": row[2], "body": row[3]}
            for row in rows
        ]

    def list_few_shot_pool(self, *, limit: int = DEFAULT_PAGE_SIZE) -> list[dict[str, Any]]:
        limit = _clamp_page(limit)
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT language, intent, tier, input_summary, draft_final, reviewer,
                       quality_score, prompt_version
                FROM few_shot_pool ORDER BY id LIMIT %s
                """,
                (limit,),
            ).fetchall()
        return [
            {
                "language": row[0],
                "intent": row[1],
                "tier": row[2],
                "input_summary": row[3],
                "draft_final": row[4],
                "reviewer": row[5],
                "quality_score": float(row[6]),
                "prompt_version": row[7],
            }
            for row in rows
        ]

    def list_access_logs(self, *, limit: int = DEFAULT_PAGE_SIZE) -> list[dict[str, Any]]:
        limit = _clamp_page(limit)
        with self._pool.connection() as conn:
            rows = conn.execute(
                """
                SELECT at, subject, role, method, path, permission, status, detail
                FROM audit_logs ORDER BY id LIMIT %s
                """,
                (limit,),
            ).fetchall()
        return [
            {
                "at": _iso(row[0]),
                "subject": row[1],
                "role": row[2],
                "method": row[3],
                "path": row[4],
                "permission": row[5],
                "status": row[6],
                "detail": row[7],
            }
            for row in rows
        ]

    def count_decisions(self, *, only_pending: bool = False) -> int:
        sql = "SELECT count(*) FROM reply_decisions"
        if only_pending:
            sql += " WHERE archived_at IS NULL"
        with self._pool.connection() as conn:
            row = conn.execute(sql).fetchone()
        return int(row[0]) if row else 0

    def count_guard_events(self) -> int:
        with self._pool.connection() as conn:
            row = conn.execute("SELECT count(*) FROM guard_events").fetchone()
        return int(row[0]) if row else 0

    def count_access_logs(self) -> int:
        with self._pool.connection() as conn:
            row = conn.execute("SELECT count(*) FROM audit_logs").fetchone()
        return int(row[0]) if row else 0


def _decision_from_row(row: Any) -> ReplyDecision | None:
    if row is None:
        return None
    payload = row[0] if isinstance(row[0], dict) else json.loads(row[0])
    try:
        return ReplyDecision.model_validate(payload)
    except Exception:
        log.warning("决策载荷结构不匹配，已跳过")
        return None


def _iso(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)
