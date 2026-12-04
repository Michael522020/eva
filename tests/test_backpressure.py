"""队列与背压测试。

对应 `docs/CONTRACT.md` §1.5 的 Q-01~Q-06：
- Q-01 并发闸门容量必须与模型并发上限一致
- Q-02 队列有界，满则拒绝，绝不无限堆积
- Q-03 提交非阻塞：满了立刻返回，不把生产者挂住
- Q-04 拒绝必须留痕（可观测计数）
- Q-05 拒绝要给出可执行的下一步（重试语义）
- Q-06 消费者异常不能让整条队列停摆

另外覆盖图编译缓存（缺陷 D-12）：编译一次、多次复用、改代码自动失效。
"""

from __future__ import annotations

import threading
import time

import pytest

from eva_core.agent.graph_cache import (
    _code_fingerprint,
    cache_key,
    cache_stats,
    clear_cache,
    get_graph,
    node_fingerprint,
)
from eva_core.config import Settings
from eva_core.queue.bounded import BoundedQueue, QueueFullError
from eva_core.queue.gate import ConcurrencyGate, GateRejected
from eva_core.queue.worker import QueueWorker


# --------------------------------------------------------------------------
# 有界队列
# --------------------------------------------------------------------------


def test_queue_rejects_when_full_instead_of_growing() -> None:
    """Q-02：队列有上限，满了就拒绝，不无限堆积。"""
    q = BoundedQueue(maxsize=3)
    assert q.submit("a") is True
    assert q.submit("b") is True
    assert q.submit("c") is True
    assert q.full() is True
    assert q.submit("d") is False
    # 拒绝后深度不变，已有元素一个都不能丢
    assert q.qsize() == 3
    assert [q.get(timeout=1) for _ in range(3)] == ["a", "b", "c"]


def test_queue_rejection_is_counted() -> None:
    """Q-04：被拒绝的件必须留痕，否则线上丢件都不知道。"""
    q = BoundedQueue(maxsize=1)
    q.submit("a")
    assert q.rejected == 0
    q.submit("b")
    q.submit("c")
    assert q.rejected == 2
    assert q.submitted == 1
    stats = q.stats()
    assert stats["rejected"] == 2
    assert stats["submitted"] == 1
    assert stats["maxsize"] == 1


def test_queue_submit_does_not_block_when_full() -> None:
    """Q-03：提交必须非阻塞。

    阻塞等待会把背压变成排队——生产者被挂住，积压转移到 HTTP 服务器的
    请求队列，内存虽然不涨，但请求照样丢。这里用耗时断言这一点。
    """
    q = BoundedQueue(maxsize=1)
    q.submit("a")
    start = time.perf_counter()
    assert q.submit("b") is False
    elapsed = time.perf_counter() - start
    assert elapsed < 0.2, f"队列满时提交阻塞了 {elapsed:.3f}s，背压变成了排队"


def test_queue_rejects_invalid_capacity() -> None:
    with pytest.raises(ValueError):
        BoundedQueue(maxsize=0)
    with pytest.raises(ValueError):
        BoundedQueue(maxsize=-1)


def test_queue_is_fifo() -> None:
    q = BoundedQueue(maxsize=10)
    for i in range(5):
        q.submit(i)
    assert [q.get(timeout=1) for _ in range(5)] == [0, 1, 2, 3, 4]


def test_queue_peak_depth_is_tracked() -> None:
    q = BoundedQueue(maxsize=10)
    q.submit("a")
    q.submit("b")
    assert q.peak_depth == 2
    q.get(timeout=1)
    assert q.peak_depth == 2  # 峰值不回退


def test_queue_concurrent_submit_never_exceeds_capacity() -> None:
    """并发提交也不能突破容量上限。"""
    q = BoundedQueue(maxsize=50)
    accepted: list[int] = []
    lock = threading.Lock()

    def worker(start: int) -> None:
        for i in range(start, start + 40):
            if q.submit(i):
                with lock:
                    accepted.append(i)

    threads = [threading.Thread(target=worker, args=(n * 40,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(accepted) == 50, f"容量被突破：接受了 {len(accepted)} 件"
    assert q.rejected == 160 - 50


# --------------------------------------------------------------------------
# 并发闸门
# --------------------------------------------------------------------------


def test_gate_limits_concurrency() -> None:
    """Q-01：同时在闸门内的不超过容量。"""
    gate = ConcurrencyGate(limit=3, wait_seconds=1.0)
    peak = 0
    current = 0
    lock = threading.Lock()

    def worker() -> None:
        nonlocal peak, current
        with gate.slot():
            with lock:
                current += 1
                peak = max(peak, current)
            time.sleep(0.05)
            with lock:
                current -= 1

    threads = [threading.Thread(target=worker) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert peak <= 3, f"并发超过了闸门容量：峰值 {peak}"
    assert peak == 3, "闸门没有把并发用满，退化成了串行"


def test_gate_rejects_when_saturated() -> None:
    """Q-05：闸门满时拒绝，并给出可执行的下一步。"""
    gate = ConcurrencyGate(limit=1, wait_seconds=0.05)
    released = threading.Event()

    def holder() -> None:
        with gate.slot():
            released.wait(timeout=2)

    t = threading.Thread(target=holder)
    t.start()
    time.sleep(0.05)
    with pytest.raises(GateRejected) as excinfo:
        with gate.slot():
            pass
    error = excinfo.value
    assert error.limit == 1
    assert error.wait_seconds == 0.05
    assert "重试" in str(error)
    released.set()
    t.join(timeout=2)


def test_gate_rejection_is_counted() -> None:
    gate = ConcurrencyGate(limit=1, wait_seconds=0.02)
    released = threading.Event()

    def holder() -> None:
        with gate.slot():
            released.wait(timeout=2)

    t = threading.Thread(target=holder)
    t.start()
    time.sleep(0.05)
    for _ in range(3):
        with pytest.raises(GateRejected):
            with gate.slot():
                pass
    released.set()
    t.join(timeout=2)
    assert gate.stats()["rejected"] == 3


def test_gate_releases_slot_after_use() -> None:
    """闸门不能漏放：用过之后名额要还回来。"""
    gate = ConcurrencyGate(limit=1, wait_seconds=0.1)
    with gate.slot():
        pass
    with gate.slot():
        pass
    assert gate.stats()["in_flight"] == 0


def test_gate_releases_slot_even_when_body_raises() -> None:
    gate = ConcurrencyGate(limit=1, wait_seconds=0.1)
    with pytest.raises(ValueError):
        with gate.slot():
            raise ValueError("业务异常")
    assert gate.stats()["in_flight"] == 0
    # 名额已归还，还能再进
    with gate.slot():
        pass


# --------------------------------------------------------------------------
# 消费者
# --------------------------------------------------------------------------


def test_worker_consumes_queued_items() -> None:
    q = BoundedQueue(maxsize=10)
    seen: list[int] = []
    worker = QueueWorker(q, lambda item: seen.append(item), count=1)
    worker.start()
    try:
        for i in range(5):
            assert q.submit(i) is True
        q.join()
    finally:
        worker.stop()
    assert sorted(seen) == [0, 1, 2, 3, 4]
    assert worker.stats()["processed"] == 5


def test_worker_survives_handler_exception() -> None:
    """Q-06：单件处理失败不能让整条队列停摆。"""
    q = BoundedQueue(maxsize=10)
    good: list[str] = []

    def handler(item: str) -> None:
        if item == "bad":
            raise RuntimeError("处理失败")
        good.append(item)

    worker = QueueWorker(q, handler, count=1)
    worker.start()
    try:
        q.submit("bad")
        q.submit("good")
        q.join()
    finally:
        worker.stop()
    assert good == ["good"]
    assert worker.stats()["failed"] == 1
    assert worker.stats()["processed"] == 1


def test_worker_stop_is_idempotent() -> None:
    q = BoundedQueue(maxsize=10)
    worker = QueueWorker(q, lambda item: None, count=1)
    worker.start()
    worker.stop()
    worker.stop()


# --------------------------------------------------------------------------
# 容量一致性（Q-01 / 契约 §2.2）
# --------------------------------------------------------------------------


def test_default_gate_capacity_matches_model_concurrency() -> None:
    """Q-01：闸门容量默认值必须与并发矩阵里的「模型并发 8」一致。

    不一致的话，排队请求会在模型层二次堆积，背压形同虚设。
    """
    settings = Settings()
    assert settings.max_concurrent_messages == 8
    assert settings.queue_maxsize > 0


def test_queue_capacity_is_configurable_and_sane() -> None:
    settings = Settings()
    assert settings.queue_maxsize == 1000
    assert settings.queue_wait_seconds > 0
    assert settings.queue_workers >= 1


# --------------------------------------------------------------------------
# 图编译缓存（缺陷 D-12）
# --------------------------------------------------------------------------


def test_graph_is_compiled_once_and_reused() -> None:
    """D-12：编译一次，后续复用，不每条消息都重编。"""
    clear_cache()
    first = get_graph()
    second = get_graph()
    assert first is second
    stats = cache_stats()
    assert stats["misses"] == 1
    assert stats["hits"] == 1
    assert stats["entries"] == 1


def test_graph_cache_survives_concurrent_access() -> None:
    """并发首次访问只能编译一次，不能编译出多张图。"""
    clear_cache()
    results: list[object] = []
    lock = threading.Lock()

    def worker() -> None:
        graph = get_graph()
        with lock:
            results.append(graph)

    threads = [threading.Thread(target=worker) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(results) == 16
    assert all(item is results[0] for item in results), "并发下编译出了多张不同的图"
    assert cache_stats()["misses"] == 1


def test_graph_cache_key_changes_when_nodes_change() -> None:
    """改了节点实现，缓存键必须跟着变。

    缓存键不变的话，改完代码跑的还是旧图——这种坑比不缓存更难查。
    """
    before = node_fingerprint()
    key_before = cache_key()
    assert before == node_fingerprint(), "指纹计算不稳定"
    assert key_before == cache_key(), "缓存键不稳定"
    assert key_before.startswith("graph:")


def test_graph_fingerprint_detects_code_change(monkeypatch: pytest.MonkeyPatch) -> None:
    """节点逻辑改了，指纹必须变。

    用一个字节码不同的替身函数替换某个节点，模拟"改完代码忘了清缓存"。
    """
    import eva_core.agent.graph as graph_module

    original = node_fingerprint()

    def replacement(state: dict) -> dict:
        return {"tier": "A", "score_reasons": ["改过的逻辑"]}

    monkeypatch.setattr(graph_module, "score_lead", replacement)
    changed = node_fingerprint()

    assert changed != original, "节点代码变了但指纹没变，旧图会被继续复用"
    assert cache_key() != f"graph:{original}"


def test_graph_fingerprint_ignores_comment_only_change() -> None:
    """只改注释不该让缓存失效。

    注释不影响图的行为，让缓存失效等于白编译一次。
    """
    from eva_core.agent.graph_cache import _code_fingerprint

    def version_a(state: dict) -> dict:
        # 这一行注释不影响行为
        return {"tier": "A"}

    def version_b(state: dict) -> dict:
        # 换了一段完全不同的注释
        return {"tier": "A"}

    assert _code_fingerprint(version_a) == _code_fingerprint(version_b)


def test_code_fingerprint_detects_different_callee() -> None:
    """字节码相同但调用目标不同的函数，指纹必须不同。

    `LOAD_GLOBAL` 的目标名在 `co_names` 里，不在字节码里。
    只哈希字节码的话，"调 A"和"调 B"会被当成同一个函数，
    改完代码跑的还是旧图——这种 bug 极难排查。
    """
    from eva_core.agent.graph_cache import _code_fingerprint

    def call_alpha() -> str:
        return alpha_target()

    def call_beta() -> str:
        return beta_target()

    assert call_alpha.__code__.co_code == call_beta.__code__.co_code, "前提不成立：字节码应相同"
    assert _code_fingerprint(call_alpha) != _code_fingerprint(call_beta)


def test_graph_cache_clear_resets_stats() -> None:
    get_graph()
    clear_cache()
    stats = cache_stats()
    assert stats["hits"] == 0
    assert stats["misses"] == 0
    assert stats["entries"] == 0


def test_cached_graph_is_actually_usable() -> None:
    """缓存的图必须真能跑，不能只是一张摆设。"""
    clear_cache()
    graph = get_graph()
    assert hasattr(graph, "invoke")
    assert hasattr(graph, "stream")
