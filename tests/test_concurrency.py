"""高并发、幂等与线程安全测试。

重点不在「跑得快」，而在「同一件事不会被做两遍」。
当前实现用进程内存储（MemoryDedupe / MemoryRepository），
check-then-add 没有锁，属于已知缺口，这里用非严格 xfail 锁定，
并由 scripts/bench.py 实测碰撞率给出具体数字。
"""

from __future__ import annotations

import asyncio
import sys
import threading
import uuid
from datetime import datetime, timezone

import pytest

from eva_core.agent.deps import DEPS
from eva_core.agent.runtime import make_deps, run_message
from eva_core.channels.alibaba import AlibabaAdapter
from eva_core.config import Settings
from eva_core.db.repository import MemoryRepository
from eva_core.ingest.dedupe import MemoryDedupe
from eva_core.contracts.models import ReviewFeedback

UTC = timezone.utc
KNOWN_GAP = pytest.mark.xfail(reason="进程内去重与反馈序号没有原子保护，属于 V2.0 已知缺口")
# 确定性复现的竞态：修好后 XPASS(strict) 会反过来报错，强制同步测试报告
DETERMINISTIC_GAP = pytest.mark.xfail(
    strict=True,
    reason="确定性复现的竞态：去重与序号都缺原子保护，属于 V2.0 已知缺口，修复后必须移除本标记",
)


def _settings() -> Settings:
    return Settings(synthetic_data=True, auto_send_enabled=False, llm_api_key="", allow_unsigned_webhooks=True)


def _payload(content: str, inquiry_id: str | None = None, thread_id: str | None = None) -> dict:
    return {
        "synthetic": True,
        "inquiry_id": inquiry_id or f"SYN-CONC-{uuid.uuid4().hex}",
        "thread_id": thread_id or f"thread-conc-{uuid.uuid4().hex}",
        "sent_time": "2026-10-27T12:00:00Z",
        "buyer_name": "Alex Example",
        "buyer_email": "alex@example.com",
        "buyer_company": "Example Imports LLC",
        "buyer_country": "US",
        "subject": "Quotation",
        "content": content,
    }


def _message(content: str, inquiry_id: str | None = None, thread_id: str | None = None):
    adapter = AlibabaAdapter(_settings())
    return adapter.parse(_payload(content, inquiry_id, thread_id))


def _run_threads(target, count: int) -> list:
    """起 count 个线程同时冲过同一个栅栏，返回各线程返回值。"""
    barrier = threading.Barrier(count)
    results: list = []
    lock = threading.Lock()

    def worker(index: int) -> None:
        barrier.wait()
        value = target(index)
        with lock:
            results.append(value)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


def _race_at_line(func, count: int, source_file: str, func_name: str, block_line: str) -> list:
    """确定性复现竞态，不靠运气。

    用线程级 trace 把所有线程拦在指定源码行之前，全部到齐后一起冲过，
    这样 check-then-add 的窗口必然被切开。
    """
    barrier = threading.Barrier(count)
    results: list = []
    lock = threading.Lock()
    source_lines: list[str] = []
    try:
        with open(source_file, "r", encoding="utf-8") as handle:
            source_lines = handle.read().splitlines()
    except OSError:
        pass

    blocked: set[int] = set()
    blocked_lock = threading.Lock()

    def tracer(frame, event, arg):  # noqa: ANN001
        if event == "call" and frame.f_code.co_name == func_name:
            frame.f_trace = tracer
            return tracer
        if event == "line":
            try:
                text = source_lines[frame.f_lineno - 1]
            except (IndexError, TypeError):
                return tracer
            if block_line in text:
                with blocked_lock:
                    first = threading.get_ident() not in blocked
                    blocked.add(threading.get_ident())
                if first:
                    barrier.wait(timeout=30)
        return tracer

    def worker(index: int) -> None:
        value = func(index)
        with lock:
            results.append(value)

    old_trace = threading.settrace(tracer)
    try:
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
    finally:
        threading.settrace(old_trace)
    return results


# --------------------------------------------------------------------------
# 幂等键
# --------------------------------------------------------------------------


def test_dedupe_claims_distinct_messages_independently() -> None:
    store = MemoryDedupe()
    assert store.claim_message("a") is True
    assert store.claim_message("b") is True
    assert store.claim_message("a") is False


def test_dedupe_rejects_repeat_of_same_message() -> None:
    store = MemoryDedupe()
    assert store.claim_message("same") is True
    assert store.claim_message("same") is False


def test_dedupe_thread_lock_is_exclusive() -> None:
    store = MemoryDedupe()
    assert store.acquire_thread("t1") is True
    assert store.acquire_thread("t1") is False
    store.release_thread("t1")
    assert store.acquire_thread("t1") is True


def test_dedupe_empty_thread_id_is_always_granted() -> None:
    store = MemoryDedupe()
    assert store.acquire_thread("") is True
    assert store.acquire_thread("") is True


@KNOWN_GAP
def test_dedupe_message_claim_is_atomic_under_threads() -> None:
    """同一 message_id 并发认领，必须只有一个成功。"""
    store = MemoryDedupe()
    original = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        results = _run_threads(lambda _: store.claim_message("same-id"), 32)
    finally:
        sys.setswitchinterval(original)
    assert sum(1 for item in results if item) == 1


@DETERMINISTIC_GAP
def test_dedupe_message_claim_is_atomic_under_deterministic_schedule() -> None:
    """确定性复现：把线程拦在 add 之前一起冲过，必须只有一个成功。

    这条不靠运气，用线程级 trace 强制所有线程在 check 与 add 之间对齐。
    """
    import eva_core.ingest.dedupe as dedupe_module

    store = MemoryDedupe()
    results = _race_at_line(
        lambda _: store.claim_message("same-id"),
        8,
        dedupe_module.__file__,
        "claim_message",
        "self.messages.add(message_id)",
    )
    assert len(results) == 8
    assert sum(1 for item in results if item) == 1, f"同一 message_id 被认领 {sum(1 for item in results if item)} 次"


@KNOWN_GAP
def test_dedupe_thread_lock_is_atomic_under_threads() -> None:
    """同一 thread_id 并发加锁，必须只有一个拿到。"""
    store = MemoryDedupe()
    original = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        results = _run_threads(lambda _: store.acquire_thread("same-thread"), 32)
    finally:
        sys.setswitchinterval(original)
    assert sum(1 for item in results if item) == 1


# --------------------------------------------------------------------------
# 仓库写入
# --------------------------------------------------------------------------


@KNOWN_GAP
def test_feedback_sequence_numbers_are_unique_under_threads() -> None:
    """并发写反馈，自增序号不能撞号。"""
    repo = MemoryRepository()
    original = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        def write(index: int) -> int:
            item = repo.add_feedback(
                ReviewFeedback(
                    message_id=f"m{index}",
                    reviewer="并发测试",
                    action="accept",
                    draft_original="原文",
                    draft_final=None,
                    reject_reason=None,
                    language="de",
                    intent="price",
                    prompt_version="v",
                    created_at=datetime(2026, 10, 27, tzinfo=UTC),
                )
            )
            return item.id

        ids = _run_threads(write, 32)
    finally:
        sys.setswitchinterval(original)
    assert len(set(ids)) == len(ids)
    assert len(ids) == 32


@DETERMINISTIC_GAP
def test_feedback_sequence_numbers_are_unique_under_deterministic_schedule() -> None:
    """确定性复现：并发写反馈，自增序号不能撞号。

    拦在 model_copy 之前，让所有线程读到同一个自增值。
    """
    import eva_core.db.repository as repo_module

    repo = MemoryRepository()

    def write(index: int) -> int:
        item = repo.add_feedback(
            ReviewFeedback(
                message_id=f"m{index}",
                reviewer="并发测试",
                action="accept",
                draft_original="原文",
                draft_final=None,
                reject_reason=None,
                language="de",
                intent="price",
                prompt_version="v",
                created_at=datetime(2026, 10, 27, tzinfo=UTC),
            )
        )
        return item.id

    ids = _race_at_line(
        write,
        8,
        repo_module.__file__,
        "add_feedback",
        "stored = item.model_copy",
    )
    assert len(ids) == 8
    assert len(set(ids)) == 8, f"反馈序号撞号：{ids}"


def test_concurrent_distinct_messages_are_all_persisted() -> None:
    """不同消息并发进来，一条都不能丢。"""
    settings = _settings()
    deps = make_deps(settings)
    count = 24
    messages = [
        _message(
            "Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days and confirm the destination port.",
            inquiry_id=f"SYN-CONC-KEEP-{i}",
            thread_id=f"thread-keep-{i}",
        )
        for i in range(count)
    ]
    original = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        _run_threads(lambda i: run_message(messages[i], deps), count)
    finally:
        sys.setswitchinterval(original)
    assert len(deps.repo.decisions) == count
    for message in messages:
        assert message.message_id in deps.repo.decisions


def test_decisions_are_consistent_with_their_message() -> None:
    """并发下每条决策必须对应自己的 message_id，不能串号。"""
    settings = _settings()
    deps = make_deps(settings)
    count = 16
    messages = [
        _message(
            f"Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days, order reference REF-{i}.",
            inquiry_id=f"SYN-CONC-MAP-{i}",
            thread_id=f"thread-map-{i}",
        )
        for i in range(count)
    ]
    original = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        _run_threads(lambda i: run_message(messages[i], deps), count)
    finally:
        sys.setswitchinterval(original)
    for message in messages:
        decision = deps.repo.decisions.get(message.message_id)
        assert decision is not None
        assert decision.message_id == message.message_id


# --------------------------------------------------------------------------
# 上下文隔离
# --------------------------------------------------------------------------


async def test_concurrent_runs_keep_separate_dependencies() -> None:
    """ContextVar 必须按任务隔离，两个任务不能互相看到对方的依赖。"""
    settings = _settings()
    deps_a = make_deps(settings)
    deps_b = make_deps(settings)
    seen: list[object] = []

    async def worker(deps) -> None:
        token = DEPS.set(deps)
        try:
            await asyncio.sleep(0)
            seen.append(DEPS.get())
        finally:
            DEPS.reset(token)

    await asyncio.gather(worker(deps_a), worker(deps_b))
    assert seen[0] is deps_a
    assert seen[1] is deps_b


async def test_concurrent_async_runs_all_succeed() -> None:
    """协程并发跑同一条消息，不能抛异常、不能丢结果。"""
    settings = _settings()
    deps = make_deps(settings)
    messages = [
        _message(
            "Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days and confirm the destination port.",
            inquiry_id=f"SYN-ASYNC-{i}",
            thread_id=f"thread-async-{i}",
        )
        for i in range(32)
    ]

    def run(index: int):
        return run_message(messages[index], deps)

    await asyncio.gather(*(asyncio.to_thread(run, i) for i in range(len(messages))))
    assert len(deps.repo.decisions) == len(messages)


# --------------------------------------------------------------------------
# Webhook 层幂等
# --------------------------------------------------------------------------


def test_webhook_duplicate_message_returns_duplicate_flag() -> None:
    from fastapi.testclient import TestClient

    from apps.api.main import app

    client = TestClient(app)
    payload = _payload(
        "Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days and confirm the destination port.",
        inquiry_id=f"SYN-WEB-DUP-{uuid.uuid4().hex}",
        thread_id=f"thread-web-{uuid.uuid4().hex}",
    )
    first = client.post("/webhooks/alibaba", json=payload)
    second = client.post("/webhooks/alibaba", json=payload)
    assert first.status_code == 200
    assert second.json() == {"duplicate": True}


@KNOWN_GAP
def test_webhook_same_message_under_concurrency_is_processed_once() -> None:
    """并发投递同一条消息，只能有一条被真正处理。"""
    from fastapi.testclient import TestClient

    from apps.api.main import app

    client = TestClient(app)
    payload = _payload(
        "Please quote EVA-SYN-X200 for 2000 pcs FOB in 30 days and confirm the destination port.",
        inquiry_id=f"SYN-WEB-RACE-{uuid.uuid4().hex}",
        thread_id=f"thread-web-race-{uuid.uuid4().hex}",
    )
    original = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        results = _run_threads(lambda _: client.post("/webhooks/alibaba", json=payload).json(), 16)
    finally:
        sys.setswitchinterval(original)
    processed = [item for item in results if item.get("duplicate") is not True]
    assert len(processed) == 1
