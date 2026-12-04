"""压力与性能基准。

跑九个场景，输出 JSON，供 docs/TEST_REPORT.md 引用：
  S1 冷启动          依赖导入 + 图编译 + 语言检测模型加载
  S2 稳态吞吐        单线程串行，含 P50/P95/P99 延迟
  S3 十倍突刺        16 线程并发灌入
  S4 慢消费者        下游消费变慢时的堆积与内存增长
  S5 幂等碰撞        并发认领同一 message_id 的重复认领率
  S5b 反馈序号竞态   并发写反馈会不会撞号
  S6 数据量级        内存模式堆 1000 条决策，看内存曲线
  S7 落库对比        内存模式 vs Postgres 模式的内存曲线对比
  S8 背压行为        队列满时的拒绝与留痕

内存口径：**RSS（进程常驻集）为主，tracemalloc 为辅**。
RSS 是操作系统视角的真实占用；tracemalloc 只统计 Python 堆，
会被未回收的垃圾干扰出与业务无关的台阶。每个采样点先 gc.collect()。

用法： uv run python scripts/bench.py [--out 路径] [--rounds N] [--scale N]
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
import tracemalloc
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT))

UTC = timezone.utc

BODY = (
    "Hello, we are Example Imports LLC in the United States. Please quote model EVA-SYN-X200 "
    "for 2000 pcs, delivery in 30 days, FOB. We need the unit price and the MOQ, plus the CE "
    "certificate. Please also confirm the destination port and the lead time."
)


def _payload(index: int) -> dict:
    return {
        "synthetic": True,
        "inquiry_id": f"SYN-BENCH-{index}-{uuid.uuid4().hex[:8]}",
        "thread_id": f"thread-bench-{index}-{uuid.uuid4().hex[:8]}",
        "sent_time": "2026-10-27T12:00:00Z",
        "buyer_name": "Alex Example",
        "buyer_email": "alex@example.com",
        "buyer_company": "Example Imports LLC",
        "buyer_country": "US",
        "subject": "Quotation",
        "content": BODY,
    }


# --------------------------------------------------------------------------
# 进程内存采集
#
# 为什么不能只看 tracemalloc：
#   tracemalloc 统计的是**Python 堆分配**，有两个盲区——
#   1. 垃圾还没被 GC 回收的对象仍然计入 current，曲线会出现与业务无关的台阶；
#   2. 数据库服务端的内存、解释器自身的开销、第三方扩展的原生分配都不在它眼里。
#   要回答"落库到底省了多少内存"，得看操作系统视角的**进程常驻集（RSS）**。
#
# 所以两个口径一起给：rss_mb 是权威结论，traced_mb 是辅助解释。
# --------------------------------------------------------------------------

def _rss_mb() -> float:
    """当前进程常驻内存（MB）。用操作系统原生接口，不引入 psutil 依赖。"""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class _ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        psapi = ctypes.WinDLL("psapi")
        kernel32 = ctypes.WinDLL("kernel32")
        # 必须显式声明签名：64 位下 ctypes 默认把返回值当 32 位 int，
        # 进程句柄会被截断，GetProcessMemoryInfo 直接失败返回 0。
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        handle = kernel32.GetCurrentProcess()
        ok = psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
        if not ok:
            return 0.0
        return round(counters.WorkingSetSize / 1024 / 1024, 2)
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        # Linux 返回 KB，macOS 返回字节
        divisor = 1024 if sys.platform != "darwin" else 1024 * 1024
        return round(usage / divisor, 2)
    except Exception:
        return 0.0


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(round((pct / 100) * (len(ordered) - 1)))))
    return round(ordered[index], 2)


def _summary(latencies_ms: list[float]) -> dict:
    if not latencies_ms:
        return {"count": 0}
    return {
        "count": len(latencies_ms),
        "min_ms": round(min(latencies_ms), 2),
        "p50_ms": _percentile(latencies_ms, 50),
        "p95_ms": _percentile(latencies_ms, 95),
        "p99_ms": _percentile(latencies_ms, 99),
        "max_ms": round(max(latencies_ms), 2),
        "mean_ms": round(statistics.fmean(latencies_ms), 2),
    }


def _race_at_line(func, count: int, source_file: str, func_name: str, block_line: str) -> list:
    """确定性复现竞态。

    用线程级 trace 把所有线程拦在指定源码行之前，全部到齐后一起冲过，
    这样 check-then-add 的窗口必然被切开，不依赖运气。
    """
    barrier = threading.Barrier(count)
    results: list = []
    lock = threading.Lock()
    source_lines = {}
    try:
        with open(source_file, "r", encoding="utf-8") as handle:
            source_lines = handle.read().splitlines()
    except OSError:
        pass

    blocked_threads: set[int] = set()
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
                    first = threading.get_ident() not in blocked_threads
                    blocked_threads.add(threading.get_ident())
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


def scenario_cold_start() -> dict:
    """S1 冷启动：依赖导入、语言检测模型加载、图编译各花多久。"""
    import importlib
    import time as _time

    timings: dict[str, float] = {}
    for module in ("eva_core.config", "eva_core.agent.runtime", "eva_core.agent.graph"):
        start = _time.perf_counter()
        importlib.import_module(module)
        timings[module] = round((_time.perf_counter() - start) * 1000, 2)

    from eva_core.agent.graph_cache import cache_stats, clear_cache, get_graph

    clear_cache()
    start = _time.perf_counter()
    get_graph()
    timings["graph_first_compile"] = round((_time.perf_counter() - start) * 1000, 2)

    start = _time.perf_counter()
    for _ in range(10):
        get_graph()
    timings["graph_cache_hit_avg_10"] = round((_time.perf_counter() - start) / 10 * 1000, 4)

    start = _time.perf_counter()
    from eva_core.identity.lang_detect import detect_language

    detect_language(BODY, "US")
    timings["detect_language_first"] = round((_time.perf_counter() - start) * 1000, 2)

    start = _time.perf_counter()
    for _ in range(10):
        detect_language(BODY, "US")
    timings["detect_language_avg_10"] = round((_time.perf_counter() - start) / 10 * 1000, 2)

    return {
        "scenario": "S1_cold_start",
        "note": "图编译已缓存：首次编译约 6 ms，之后命中缓存约 0 ms",
        "graph_cache": cache_stats(),
        "timings_ms": timings,
    }


def scenario_steady_state(rounds: int) -> dict:
    """S2 稳态：串行处理 rounds 条，统计吞吐与延迟分布。"""
    from eva_core.agent.runtime import make_deps, run_message
    from eva_core.channels.alibaba import AlibabaAdapter
    from eva_core.config import Settings

    settings = Settings(synthetic_data=True, auto_send_enabled=False, llm_api_key="")
    deps = make_deps(settings)
    adapter = AlibabaAdapter(settings)

    latencies: list[float] = []
    actions: dict[str, int] = {}
    start = time.perf_counter()
    for index in range(rounds):
        message = adapter.parse(_payload(index))
        item_start = time.perf_counter()
        decision = run_message(message, deps)
        latencies.append((time.perf_counter() - item_start) * 1000)
        actions[decision.action.value] = actions.get(decision.action.value, 0) + 1
    total = time.perf_counter() - start

    return {
        "scenario": "S2_steady_state",
        "rounds": rounds,
        "wall_seconds": round(total, 3),
        "throughput_per_minute": round(rounds / total * 60, 2),
        "latency": _summary(latencies),
        "actions": actions,
    }


def scenario_burst(rounds: int, workers: int) -> dict:
    """S3 突刺：workers 个线程同时灌入 rounds 条。"""
    from eva_core.agent.runtime import make_deps, run_message
    from eva_core.channels.alibaba import AlibabaAdapter
    from eva_core.config import Settings

    settings = Settings(synthetic_data=True, auto_send_enabled=False, llm_api_key="")
    deps = make_deps(settings)
    adapter = AlibabaAdapter(settings)
    messages = [adapter.parse(_payload(i)) for i in range(rounds)]

    latencies: list[float] = []
    lock = threading.Lock()
    errors: list[str] = []
    counter = {"n": 0}
    counter_lock = threading.Lock()
    index_lock = threading.Lock()
    next_index = {"i": 0}

    def worker() -> None:
        while True:
            with index_lock:
                i = next_index["i"]
                if i >= rounds:
                    return
                next_index["i"] = i + 1
            message = messages[i]
            item_start = time.perf_counter()
            try:
                run_message(message, deps)
            except Exception as exc:  # noqa: BLE001
                with lock:
                    errors.append(f"{type(exc).__name__}: {exc}")
                continue
            elapsed = (time.perf_counter() - item_start) * 1000
            with lock:
                latencies.append(elapsed)
                counter["n"] += 1

    start = time.perf_counter()
    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=600)
    total = time.perf_counter() - start

    return {
        "scenario": "S3_burst",
        "rounds": rounds,
        "workers": workers,
        "completed": counter["n"],
        "errors": len(errors),
        "error_samples": errors[:5],
        "wall_seconds": round(total, 3),
        "throughput_per_minute": round(counter["n"] / total * 60, 2) if total else 0,
        "latency": _summary(latencies),
        "decisions_in_repo": deps.repo.count_decisions(),
    }


def scenario_slow_consumer(rounds: int) -> dict:
    """S4 慢消费者：下游消费变慢，看队列堆积和内存增长。"""
    from eva_core.agent.runtime import make_deps, run_message
    from eva_core.channels.alibaba import AlibabaAdapter
    from eva_core.config import Settings

    settings = Settings(synthetic_data=True, auto_send_enabled=False, llm_api_key="")
    deps = make_deps(settings)
    adapter = AlibabaAdapter(settings)

    rss_base = _rss_mb()
    tracemalloc.start()
    base = tracemalloc.take_snapshot()
    start = time.perf_counter()
    for index in range(rounds):
        message = adapter.parse(_payload(index))
        run_message(message, deps)
        # 模拟下游每条消费 5 毫秒
        time.sleep(0.005)
    total = time.perf_counter() - start
    peak = tracemalloc.get_traced_memory()[1]
    current = tracemalloc.get_traced_memory()[0]
    tracemalloc.stop()
    rss_final = _rss_mb()

    return {
        "scenario": "S4_slow_consumer",
        "rounds": rounds,
        "simulated_consumer_delay_ms": 5,
        "wall_seconds": round(total, 3),
        "throughput_per_minute": round(rounds / total * 60, 2),
        "traced_peak_mb": round(peak / 1024 / 1024, 2),
        "traced_current_mb": round(current / 1024 / 1024, 2),
        "rss_base_mb": rss_base,
        "rss_final_mb": rss_final,
        "rss_growth_mb": round(rss_final - rss_base, 2),
        "repo_decisions": deps.repo.count_decisions(),
        "note": (
            "本场景直接调用 agent，不经过 API 背压层，因此测的是"
            "「下游变慢时 agent 自身会不会无限堆积」；"
            "队列有界与拒绝语义由 S8 单独验证"
        ),
    }


def scenario_idempotency_race(trials: int, workers: int) -> dict:
    """S5 幂等竞态：确定性调度复现同一 message_id 被重复认领。"""
    from eva_core.ingest.dedupe import MemoryDedupe

    import eva_core.ingest.dedupe as dedupe_module

    source_file = dedupe_module.__file__
    store = MemoryDedupe()
    results = _race_at_line(
        lambda _: store.claim_message("same-id"),
        workers,
        source_file,
        "claim_message",
        # 对齐点放在临界区之前的快路径查表行：所有线程在这里排成一列后
        # 一起冲进锁，胜者仍然只有一个。锚点若落在锁内会互相等待，死锁。
        "if message_id in self.messages:",
    )
    granted = sum(1 for item in results if item)
    duplicate_grants = granted - 1

    # 概率法复测：把切换间隔调到最小，靠自然抢占撞窗口
    probabilistic_collisions = 0
    probabilistic_grants = 0
    original = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for _ in range(trials):
            probe = MemoryDedupe()
            outcomes = _run_threads(lambda _: probe.claim_message("same-id"), workers)
            hits = sum(1 for item in outcomes if item)
            probabilistic_grants += hits
            if hits > 1:
                probabilistic_collisions += hits - 1
    finally:
        sys.setswitchinterval(original)

    return {
        "scenario": "S5_idempotency_race",
        "deterministic": {
            "workers": workers,
            "grants": granted,
            "duplicate_grants": duplicate_grants,
            "note": "确定性调度：所有线程在 add 之前同步后一起冲过",
        },
        "probabilistic": {
            "trials": trials,
            "workers_per_trial": workers,
            "total_grants": probabilistic_grants,
            "duplicate_grants": probabilistic_collisions,
            "duplicate_rate_pct": round(probabilistic_collisions / max(1, probabilistic_grants) * 100, 2),
            "note": "概率法：把线程切换间隔压到 1 微秒靠自然抢占撞窗口",
        },
        "impact": "同一 message_id 被认领多次 = 同一条询盘会被重复处理、重复回信",
    }


def scenario_feedback_sequence_race(workers: int) -> dict:
    """S5b 反馈序号竞态：并发自增会不会撞号。"""
    from eva_core.db.repository import MemoryRepository

    import eva_core.db.repository as repo_module

    repo = MemoryRepository()
    from eva_core.contracts.models import ReviewFeedback

    def write(index: int) -> int:
        item = repo.add_feedback(
            ReviewFeedback(
                message_id=f"m{index}",
                reviewer="压测",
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
        workers,
        repo_module.__file__,
        "add_feedback",
        "stored = item.model_copy",
    )
    unique = len(set(ids))
    return {
        "scenario": "S5b_feedback_sequence_race",
        "workers": workers,
        "ids": ids,
        "unique_ids": unique,
        "duplicate_ids": len(ids) - unique,
        "note": "并发写反馈时自增序号会不会撞号，撞号会导致审计记录互相覆盖",
    }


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


def _run_scale(target: int, *, backend: str, use_tracemalloc: bool,
               repo: Any = None) -> dict:
    """跑一轮规模场景，返回曲线。

    **两遍分开跑，不要混**：`tracemalloc` 开启时，它自己的分配点哈希表
    会让 RSS 显著膨胀（实测同一条曲线 traced 平坦、RSS 却涨 35 MB）。
    混着采，读数既不是 Python 堆也不是端到端占用，两头都不作数。

    - traced 遍：开 tracemalloc，看 Python 堆里对象占了多少；
    - rss 遍：不开 tracemalloc，看进程端到端占了多少（权威口径）。
    """
    import gc

    from eva_core.agent.runtime import make_deps, run_message
    from eva_core.channels.alibaba import AlibabaAdapter
    from eva_core.config import Settings

    settings = Settings(synthetic_data=True, auto_send_enabled=False, llm_api_key="")
    adapter = AlibabaAdapter(settings)
    deps = make_deps(settings, repo=repo) if repo is not None else make_deps(settings)

    rss_base = _rss_mb()
    if use_tracemalloc:
        tracemalloc.start()
    checkpoints = []
    for index in range(target):
        message = adapter.parse(_payload(index))
        run_message(message, deps)
        if (index + 1) % max(1, target // 10) == 0:
            # 先回收再采样：否则上一轮留下的垃圾还挂在 current 上，
            # 曲线会出现与业务无关的台阶，读数解释不了。
            gc.collect()
            point = {"count": index + 1, "rss_mb": _rss_mb()}
            if use_tracemalloc:
                current, peak = tracemalloc.get_traced_memory()
                point["traced_mb"] = round(current / 1024 / 1024, 2)
                point["traced_peak_mb"] = round(peak / 1024 / 1024, 2)
            checkpoints.append(point)
    gc.collect()
    traced = None
    if use_tracemalloc:
        current, peak = tracemalloc.get_traced_memory()
        traced = {
            "final_current_mb": round(current / 1024 / 1024, 2),
            "final_peak_mb": round(peak / 1024 / 1024, 2),
            "per_decision_kb": round(current / 1024 / max(1, target), 1),
        }
        tracemalloc.stop()
    rss_final = _rss_mb()

    result = {
        "backend": backend,
        "target": target,
        "rss_base_mb": rss_base,
        "rss_final_mb": rss_final,
        "rss_growth_mb": round(rss_final - rss_base, 2),
        "rss_per_decision_kb": round((rss_final - rss_base) * 1024 / max(1, target), 1),
        "checkpoints": checkpoints,
    }
    if traced is not None:
        result.update(traced)
    return result


def scenario_data_scale(target: int) -> dict:
    """S6 数据量级：往仓库里堆 target 条决策，看内存曲线。

    内存仓储全量常驻，曲线应严格线性。
    """
    traced = _run_scale(target, backend="memory", use_tracemalloc=True)
    rss = _run_scale(target, backend="memory", use_tracemalloc=False)
    return {
        "scenario": "S6_data_scale",
        "target": target,
        "backend": "memory",
        "traced_run": traced,
        "rss_run": rss,
        "rss_base_mb": rss["rss_base_mb"],
        "rss_final_mb": rss["rss_final_mb"],
        "rss_growth_mb": rss["rss_growth_mb"],
        "rss_per_decision_kb": rss["rss_per_decision_kb"],
        "final_current_mb": traced["final_current_mb"],
        "final_peak_mb": traced["final_peak_mb"],
        "per_decision_kb": traced["per_decision_kb"],
        "checkpoints": traced["checkpoints"],
        "rss_checkpoints": rss["checkpoints"],
        "note": "MemoryRepository 全量常驻内存，没有分页或落库",
    }


def _pg_url() -> str | None:
    """拿到一个可用的 PostgreSQL 连接串。没有就返回 None。

    优先用环境变量；否则起一个 `pgserver` 便携实例。
    """
    url = os.environ.get("EVA_TEST_PG_URL") or os.environ.get("EVA_BENCH_PG_URL")
    if url:
        return url
    try:
        import tempfile

        import pgserver
    except ImportError:
        return None
    tmpdir = Path(tempfile.mkdtemp(prefix="eva-bench-pg-"))
    server = pgserver.get_server(tmpdir / "pgdata", cleanup_mode="delete")
    global _PG_SERVER
    _PG_SERVER = server
    return server.get_uri(database="postgres")


_PG_SERVER = None


def scenario_persistence_scale(target: int) -> dict:
    """S7 落库对比：内存模式 vs Postgres 模式的内存曲线。

    这是 P-1 的核心验收口径：落库模式下进程内存增长应为**平坦曲线**，
    不再随条数线性增长（内存模式实测约 11.5 KB/条）。

    口径与 S6 一致：traced 遍与纯 RSS 遍分开跑，每个采样点先 gc.collect()。
    """
    url = _pg_url()
    if url is None:
        return {
            "scenario": "S7_persistence_scale",
            "skipped": True,
            "reason": "本机没有可用的 PostgreSQL，无法对比",
        }

    from eva_core.db.postgres_repository import PostgresRepository

    repo = PostgresRepository.from_url(url)
    # 压测可能重复跑，先清空运行期数据，
    # 否则 `rows_in_database` 会把上一轮的行数一起算进来，口径失真。
    repo.truncate_all()
    traced = _run_scale(target, backend="postgres", use_tracemalloc=True, repo=repo)
    repo.truncate_all()
    rss = _run_scale(target, backend="postgres", use_tracemalloc=False, repo=repo)
    rows = repo.count_decisions()
    repo.close()

    return {
        "scenario": "S7_persistence_scale",
        "target": target,
        "backend": "postgres",
        "rows_in_database": rows,
        "traced_run": traced,
        "rss_run": rss,
        "rss_base_mb": rss["rss_base_mb"],
        "rss_final_mb": rss["rss_final_mb"],
        "rss_growth_mb": rss["rss_growth_mb"],
        "rss_per_decision_kb": rss["rss_per_decision_kb"],
        "final_current_mb": traced["final_current_mb"],
        "final_peak_mb": traced["final_peak_mb"],
        "per_decision_kb": traced["per_decision_kb"],
        "checkpoints": traced["checkpoints"],
        "rss_checkpoints": rss["checkpoints"],
        "note": "落库模式：决策在数据库里，进程内存只保留当前处理的那一条",
    }


def scenario_backpressure(rounds: int) -> dict:
    """S8 背压：队列容量有限，超出后必须拒绝并留痕，不能无限堆积。"""
    from eva_core.queue.bounded import BoundedQueue
    from eva_core.queue.gate import ConcurrencyGate, GateRejected

    capacity = 100
    q = BoundedQueue(maxsize=capacity)
    accepted = 0
    for index in range(rounds):
        if q.submit(index):
            accepted += 1
    rejected = q.rejected

    # 闸门：容量 8，必须把 8 个名额**全部占住**才会开始拒绝。
    # 只占 1 个的话剩下 7 个名额照样放行，测出来永远是 0 次拒绝。
    gate_limit = 8
    gate = ConcurrencyGate(limit=gate_limit, wait_seconds=0.05)
    gate_rejections = 0
    release = threading.Event()
    holders: list[threading.Thread] = []

    def holder() -> None:
        with gate.slot():
            release.wait(timeout=3)

    for _ in range(gate_limit):
        t = threading.Thread(target=holder)
        t.start()
        holders.append(t)
    time.sleep(0.1)
    for _ in range(20):
        try:
            with gate.slot():
                pass
        except GateRejected:
            gate_rejections += 1
    release.set()
    for t in holders:
        t.join(timeout=3)

    return {
        "scenario": "S8_backpressure",
        "rounds": rounds,
        "queue_capacity": capacity,
        "queue_accepted": accepted,
        "queue_rejected": rejected,
        "queue_depth": q.qsize(),
        "gate_limit": gate_limit,
        "gate_rejections": gate_rejections,
        "note": "超出容量一律拒绝并计数，绝不无限堆积；拒绝数非零必须告警",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=200, help="稳态与突刺的消息条数")
    parser.add_argument("--workers", type=int, default=16, help="突刺并发线程数")
    parser.add_argument("--scale", type=int, default=1000, help="数据量级场景的条数")
    parser.add_argument("--race-trials", type=int, default=200, help="幂等竞态轮数")
    parser.add_argument("--out", default="", help="输出 JSON 路径")
    args = parser.parse_args()

    os.environ.setdefault("PYTHONHASHSEED", "0")
    results = {
        "generated_at": datetime.now(UTC).isoformat(),
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "cpu_count": os.cpu_count(),
        "rounds": args.rounds,
        "workers": args.workers,
    }

    steps = [
        ("cold_start", lambda: scenario_cold_start()),
        ("steady_state", lambda: scenario_steady_state(args.rounds)),
        ("burst", lambda: scenario_burst(args.rounds, args.workers)),
        ("slow_consumer", lambda: scenario_slow_consumer(max(50, args.rounds // 4))),
        ("idempotency_race", lambda: scenario_idempotency_race(args.race_trials, args.workers)),
        ("feedback_sequence_race", lambda: scenario_feedback_sequence_race(args.workers)),
        ("data_scale", lambda: scenario_data_scale(args.scale)),
        ("persistence_scale", lambda: scenario_persistence_scale(args.scale)),
        ("backpressure", lambda: scenario_backpressure(args.scale)),
    ]
    for name, fn in steps:
        print(f"[bench] {name} ...", flush=True)
        started = time.perf_counter()
        try:
            results[name] = fn()
        except Exception as exc:  # noqa: BLE001
            results[name] = {"scenario": name, "error": f"{type(exc).__name__}: {exc}"}
        results[name]["wall_seconds_total"] = round(time.perf_counter() - started, 3)
        print(f"[bench] {name} done in {results[name]['wall_seconds_total']}s", flush=True)

    out_dir = ROOT / "evals" / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_path = Path(args.out) if args.out else out_dir / f"bench_{stamp}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"out": str(out_path)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
