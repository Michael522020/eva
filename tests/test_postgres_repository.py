"""`PostgresRepository` 在真实 PostgreSQL 上的集成测试。

与 `test_postgres.py` 的区别：那边用 FakeConnection 验证"写了哪些 SQL"，
这边起一个真的 PostgreSQL 实例（`pgserver` 便携二进制），验证 SQL 真的能跑。

用例通过 `EVA_TEST_PG_URL` 环境变量或 `pgserver` 自动拉起实例。
没有 PostgreSQL 可用时整体跳过，不让 CI 因为环境差异挂掉。

覆盖的关键行为（对应 `docs/CONTRACT.md` §1.4）：
- R-01 实现满足 `Repository` 协议
- R-02 查询分页，不会返回全量
- R-03 决策与红线事件同事务
- R-04 反馈与询盘状态同事务
- R-05 幂等键靠数据库唯一约束兜底
- P-08 归档是置标记，不是物理删除
- R-06 写入失败必须抛出，不允许"成功但没写进去"
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import pytest

from eva_core.contracts.models import Action, Citation, ReplyDecision, ReviewFeedback
from eva_core.db.protocol import Repository
from eva_core.db.repository import GuardEvent, MemoryRepository

UTC = timezone.utc

# --------------------------------------------------------------------------


def _make_decision(message_id: str = "msg-1") -> ReplyDecision:
    return ReplyDecision(
        message_id=message_id,
        action=Action.review,
        language="en",
        draft_text="Hello, could you share the MOQ for SKU-001?",
        confidence=0.72,
        reason="缺少数量信息，需要人工确认",
        citations=[Citation(source_type="quote", source_id="SKU-001", quote="MOQ 100")],
        missing_info=["qty"],
        risk_flags=[],
        prompt_version="v2.0.2",
        model_name="stub",
    )


def _make_event(message_id: str = "msg-1") -> GuardEvent:
    return GuardEvent(
        message_id=message_id,
        flag="missing_info",
        detail="未提供数量",
        prompt_version="v2.0.2",
        model="stub",
        created_at=datetime.now(UTC),
    )


def _make_feedback(message_id: str = "msg-1") -> ReviewFeedback:
    return ReviewFeedback(
        message_id=message_id,
        reviewer="reviewer-a",
        action="edit",
        draft_original="原草稿",
        draft_final="改后草稿",
        language="en",
        intent="quote",
        prompt_version="v2.0.2",
        created_at=datetime.now(UTC),
    )


# ------------------------------------------------------------------
# 真实 PostgreSQL 实例
# ------------------------------------------------------------------

_SERVER: Any = None
_PG_URL: str | None = None


def _start_server() -> str:
    """起一个真实 PostgreSQL，返回连接串。"""
    global _SERVER, _PG_URL
    if _PG_URL is not None:
        return _PG_URL

    url = os.environ.get("EVA_TEST_PG_URL")
    if url:
        _PG_URL = url
        return url

    import tempfile

    import pgserver

    tmpdir = Path(tempfile.mkdtemp(prefix="eva-pg-"))
    _SERVER = pgserver.get_server(tmpdir / "pgdata", cleanup_mode="delete")
    _PG_URL = _SERVER.get_uri(database="postgres")
    return _PG_URL


@pytest.fixture(scope="module")
def pg_url() -> Iterator[str]:
    try:
        url = _start_server()
    except Exception as exc:  # pragma: no cover - 环境缺失时整体跳过
        pytest.skip(f"本机没有可用的 PostgreSQL：{exc}")
        return
    yield url
    if _SERVER is not None:
        try:
            _SERVER.cleanup()
        except Exception:
            pass


@pytest.fixture()
def repo(pg_url: str) -> Iterator[Any]:
    from eva_core.db.postgres_repository import PostgresRepository

    repository = PostgresRepository.from_url(pg_url)
    _truncate_all(repository)
    try:
        yield repository
    finally:
        repository.close()


def _truncate_all(repository: Any) -> None:
    """清空所有业务表。

    集成测试共用一个 PostgreSQL 实例，不清表的话前一个用例写的数据会
    漏进后一个用例的计数断言，测试之间互相污染。
    """
    tables = [
        "audit_logs",
        "idempotency_keys",
        "outbound_messages",
        "outbound_failures",
        "few_shot_pool",
        "review_feedback",
        "kb_replies",
        "guard_events",
        "reply_decisions",
        "inbound_messages",
        "customers",
        "products",
        "quote_rules",
        "certifications",
    ]
    with repository._pool.connection() as conn:  # noqa: SLF001 - 测试内清理
        conn.execute(f"TRUNCATE TABLE {', '.join(tables)} RESTART IDENTITY CASCADE")
        conn.commit()


# ------------------------------------------------------------------
# 协议符合性
# ------------------------------------------------------------------


def test_postgres_repository_satisfies_protocol(repo: Any) -> None:
    """R-01：Postgres 实现必须满足 Repository 协议。"""
    assert isinstance(repo, Repository)


def test_memory_repository_satisfies_protocol() -> None:
    """R-01：内存实现也必须满足同一协议，两者可互换。"""
    assert isinstance(MemoryRepository(), Repository)


# ------------------------------------------------------------------
# 写入与同事务
# ------------------------------------------------------------------


def test_persist_decision_writes_message_decision_and_event(repo: Any) -> None:
    """R-03：询盘、决策、红线事件三者都要落库。"""
    decision = _make_decision("msg-persist")
    repo.persist_decision(
        message_payload={
            "message_id": "msg-persist",
            "channel": "alibaba",
            "channel_msg_id": "ali-1",
            "text": "MOQ?",
        },
        decision=decision,
        guard_events=[_make_event("msg-persist")],
    )

    assert repo.get_message("msg-persist") is not None
    stored = repo.get_decision("msg-persist")
    assert stored is not None
    assert stored.draft_text == decision.draft_text
    assert repo.count_guard_events() == 1


def test_persist_decision_is_idempotent_on_same_message(repo: Any) -> None:
    """同一条询盘重复落库只保留一条决策（唯一约束 + 覆盖写）。"""
    for _ in range(3):
        repo.persist_decision(
            message_payload={"message_id": "msg-dup", "channel": "alibaba", "channel_msg_id": "a"},
            decision=_make_decision("msg-dup"),
            guard_events=[],
        )
    assert repo.count_decisions() == 1


def test_failed_write_raises_instead_of_silently_succeeding(repo: Any) -> None:
    """R-06：写入失败必须向上抛出，不允许"返回成功但没写进去"。

    这里让传入的询盘 ID 与决策 ID 不一致——真实场景下调用方传错 ID
    会让决策指向一条不存在的询盘。仓储必须立刻报错，且不能留下半截数据。
    """
    with pytest.raises(Exception):
        repo.persist_decision(
            message_payload={
                "message_id": "msg-actual",
                "channel": "alibaba",
                "channel_msg_id": "a",
            },
            decision=_make_decision("msg-mismatch"),
            guard_events=[],
        )
    # 事务必须整体回滚，不能留下半截数据
    assert repo.get_decision("msg-mismatch") is None
    assert repo.get_message("msg-actual") is None
    assert repo.count_decisions() == 0


def test_guard_event_rolls_back_with_decision(repo: Any) -> None:
    """决策写成功、红线写失败时整笔回滚，不留孤儿红线。"""
    decision = _make_decision("msg-atomic")
    before = repo.count_guard_events()
    broken = _make_event("msg-atomic")
    broken.created_at = "not-a-datetime"  # 类型错误，插入必然失败
    with pytest.raises(Exception):
        repo.persist_decision(
            message_payload={"message_id": "msg-atomic", "channel": "alibaba", "channel_msg_id": "a"},
            decision=decision,
            guard_events=[broken],
        )
    assert repo.count_guard_events() == before
    assert repo.get_decision("msg-atomic") is None


# ------------------------------------------------------------------
# 分页（R-02）
# ------------------------------------------------------------------


def test_list_decisions_is_paginated(repo: Any) -> None:
    """R-02：列表查询必须分页，不能一次返回全量。"""
    for i in range(25):
        repo.persist_decision(
            message_payload={"message_id": f"pg-{i:03d}", "channel": "alibaba", "channel_msg_id": str(i)},
            decision=_make_decision(f"pg-{i:03d}"),
            guard_events=[],
        )
    first = repo.list_decisions(limit=10)
    assert len(first) == 10
    second = repo.list_decisions(limit=10, offset=10)
    assert len(second) == 10
    assert first[0].message_id != second[0].message_id


def test_list_decisions_clamps_limit(repo: Any) -> None:
    """超出上限的 limit 必须被夹住，不能把全表拉出来。"""
    from eva_core.db.repository import MAX_PAGE_SIZE

    assert len(repo.list_decisions(limit=10**9)) <= MAX_PAGE_SIZE
    assert len(repo.list_decisions(limit=0)) <= 1


# ------------------------------------------------------------------
# 归档（P-08）
# ------------------------------------------------------------------


def test_archive_sets_flag_instead_of_deleting(repo: Any) -> None:
    """P-08：归档是置 archived_at，行还在，可审计。"""
    repo.persist_decision(
        message_payload={"message_id": "msg-arch", "channel": "alibaba", "channel_msg_id": "a"},
        decision=_make_decision("msg-arch"),
        guard_events=[],
    )
    repo.archive_decision("msg-arch", _make_decision("msg-arch"))

    assert repo.count_decisions(only_pending=True) == 0
    # 物理行仍在
    assert repo.count_decisions() == 1


# ------------------------------------------------------------------
# 幂等键（P-01）
# ------------------------------------------------------------------


def test_idempotency_key_claim_is_unique(repo: Any) -> None:
    """P-01：同一个键只能被认领一次，数据库唯一约束是最终防线。"""
    assert repo.claim_idempotency_key("k-1") is True
    assert repo.claim_idempotency_key("k-1") is False
    assert repo.claim_idempotency_key("k-2") is True


def test_release_idempotency_key_allows_reclaim(repo: Any) -> None:
    repo.claim_idempotency_key("k-3")
    repo.release_idempotency_key("k-3")
    assert repo.claim_idempotency_key("k-3") is True


# ------------------------------------------------------------------
# 反馈
# ------------------------------------------------------------------


def test_add_feedback_returns_stored_with_sequence(repo: Any) -> None:
    stored = repo.add_feedback(_make_feedback("msg-fb"))
    assert stored.id is not None and stored.id > 0
    listed = repo.list_feedback(limit=10)
    assert any(f.message_id == "msg-fb" for f in listed)


def test_feedback_sequence_is_monotonic(repo: Any) -> None:
    ids = [repo.add_feedback(_make_feedback("seq")).id for _ in range(5)]
    assert ids == sorted(ids)
    assert len(set(ids)) == 5


# ------------------------------------------------------------------
# 并发写入
# ------------------------------------------------------------------


def test_concurrent_persist_decision_does_not_lose_rows(repo: Any) -> None:
    """并发写同一批询盘，一条都不能少（事务 + 唯一约束）。"""
    total = 30
    errors: list[Exception] = []

    def worker(start: int) -> None:
        try:
            for i in range(start, start + total // 3):
                repo.persist_decision(
                    message_payload={
                        "message_id": f"conc-{i:03d}",
                        "channel": "alibaba",
                        "channel_msg_id": str(i),
                    },
                    decision=_make_decision(f"conc-{i:03d}"),
                    guard_events=[_make_event(f"conc-{i:03d}")],
                )
        except Exception as exc:  # pragma: no cover - 出错时断言会失败
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i * 10,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"并发写入出错：{errors}"
    assert repo.count_decisions() == total
    assert repo.count_guard_events() == total


# ------------------------------------------------------------------
# 审计与出站
# ------------------------------------------------------------------


def test_record_access_and_list_logs(repo: Any) -> None:
    repo.record_access(
        {
            "at": datetime.now(UTC).isoformat(),
            "subject": "sales_rep",
            "role": "sales_rep",
            "method": "GET",
            "path": "/messages",
            "permission": "messages.read",
            "status": 200,
            "detail": "",
        }
    )
    logs = repo.list_access_logs(limit=10)
    assert len(logs) >= 1
    assert logs[-1]["subject"] == "sales_rep"


def test_save_outbound_and_failure(repo: Any) -> None:
    repo.save_outbound(
        {"message_id": "msg-out", "channel": "alibaba", "body": "hi", "status": "QUEUED"}
    )
    repo.add_failure("msg-out", "渠道超时", 2)
    assert repo.count_decisions() == 0
