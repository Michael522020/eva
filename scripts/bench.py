"""压力与性能基准。

跑六个场景，输出 JSON，供 docs/TEST_REPORT.md 引用：
  S1 冷启动          依赖导入 + 图编译 + 语言检测模型加载
  S2 稳态吞吐        单线程串行，含 P50/P95/P99 延迟
  S3 十倍突刺        16 线程并发灌入
  S4 慢消费者        下游消费变慢时的堆积与内存增长
  S5 幂等碰撞        并发认领同一 message_id 的重复认领率
  S6 数据量级        内存里堆 1 万条决策，看内存曲线

用法： uv run python scripts/bench.py [--out 路径] [--rounds N]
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

    start = _time.perf_counter()
    from eva_core.agent.graph import build_graph

    build_graph()
    timings["build_graph_first"] = round((_time.perf_counter() - start) * 1000, 2)

    start = _time.perf_counter()
    build_graph()
    timings["build_graph_cached_none"] = round((_time.perf_counter() - start) * 1000, 2)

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
        "note": "build_graph 每条消息都会重新编译一次，第二次耗时即为单次编译开销",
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
        "decisions_in_repo": len(deps.repo.decisions),
    }


def scenario_slow_consumer(rounds: int) -> dict:
    """S4 慢消费者：下游消费变慢，看队列堆积和内存增长。"""
    from eva_core.agent.runtime import make_deps, run_message
    from eva_core.channels.alibaba import AlibabaAdapter
    from eva_core.config import Settings

    settings = Settings(synthetic_data=True, auto_send_enabled=False, llm_api_key="")
    deps = make_deps(settings)
    adapter = AlibabaAdapter(settings)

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

    return {
        "scenario": "S4_slow_consumer",
        "rounds": rounds,
        "simulated_consumer_delay_ms": 5,
        "wall_seconds": round(total, 3),
        "throughput_per_minute": round(rounds / total * 60, 2),
        "traced_peak_mb": round(peak / 1024 / 1024, 2),
        "traced_current_mb": round(current / 1024 / 1024, 2),
        "repo_decisions": len(deps.repo.decisions),
        "note": "消费端变慢时没有背压机制，队列会一直涨",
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


def scenario_data_scale(target: int) -> dict:
    """S6 数据量级：往仓库里堆 target 条决策，看内存曲线。"""
    from eva_core.agent.runtime import make_deps, run_message
    from eva_core.channels.alibaba import AlibabaAdapter
    from eva_core.config import Settings

    settings = Settings(synthetic_data=True, auto_send_enabled=False, llm_api_key="")
    deps = make_deps(settings)
    adapter = AlibabaAdapter(settings)

    tracemalloc.start()
    checkpoints = []
    for index in range(target):
        message = adapter.parse(_payload(index))
        run_message(message, deps)
        if (index + 1) % max(1, target // 10) == 0:
            current, peak = tracemalloc.get_traced_memory()
            checkpoints.append(
                {
                    "count": index + 1,
                    "current_mb": round(current / 1024 / 1024, 2),
                    "peak_mb": round(peak / 1024 / 1024, 2),
                }
            )
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return {
        "scenario": "S6_data_scale",
        "target": target,
        "final_current_mb": round(current / 1024 / 1024, 2),
        "final_peak_mb": round(peak / 1024 / 1024, 2),
        "per_decision_kb": round(current / 1024 / max(1, target), 1),
        "checkpoints": checkpoints,
        "note": "MemoryRepository 全量常驻内存，没有分页或落库",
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
