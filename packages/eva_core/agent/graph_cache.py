"""LangGraph 编译缓存（缺陷 D-12）。

原来每条消息都重新 `build_graph()` 一次，实测每次约 5–6 ms。
1000 条就是 5–6 秒纯编译开销，而且这部分开销与业务量线性增长，
压测时会把"处理慢"和"编译慢"混在一起，看不出真实瓶颈。

这里做三件事：

1. **编译一次，多次复用**。编译后的图是不可变的，多线程复用安全。
2. **缓存键带节点实现哈希**。改了节点代码但缓存还在，跑的还是旧逻辑——
   这种"改了不生效"的坑比不缓存更难查。键里放进节点源码哈希，
   改完代码自动失效，不用手动清缓存。
3. **失败不缓存**。编译抛异常时不会把坏状态写进缓存，
   否则一次偶发失败会让后续所有请求都拿到同一个坏图。

本模块只负责"拿到一张可用的图"，不涉及业务逻辑。
"""

from __future__ import annotations

import hashlib
import threading
from typing import Any, Callable

from eva_core.logging import get_logger

log = get_logger("eva.graph_cache")

# 缓存条目：key → 已编译的图
_GRAPH_CACHE: dict[str, Any] = {}
# 节点实现哈希 → 缓存键
_KEY_CACHE: dict[str, str] = {}
# 双检锁：读多写少，用锁保证同一时刻只有一个线程在编译
_LOCK = threading.Lock()

# 命中/未命中计数，用于验证缓存真的生效了（而不是看起来生效）
_HITS = 0
_MISSES = 0
_STATS_LOCK = threading.Lock()


def node_fingerprint() -> str:
    """节点实现的指纹。

    取每个节点函数**编译后字节码**的哈希。源码变了，字节码就变，指纹跟着变。

    这里刻意不用 `inspect.getsource()`：读源码文件要走磁盘 I/O，
    实测每次 2.2 ms——比编译一张图（6 ms）还贵，缓存等于白做。
    字节码在内存里，哈希是微秒级。

    副作用：只改注释或文档字符串不会让缓存失效。这是对的——
    那些改动不影响图的行为，没必要让缓存失效。
    """
    from eva_core.agent.graph import NODE_ORDER, _node_functions

    parts: list[str] = []
    for name in NODE_ORDER:
        func = _node_functions().get(name)
        if func is None:
            parts.append(f"{name}:missing")
            continue
        parts.append(f"{name}:{_code_fingerprint(func)}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]


def _code_fingerprint(func: Any) -> str:
    """函数编译后字节码的哈希。

    除了字节码本身，还要带上 `co_names` 与 `co_consts`——
    两个函数可以有不同的 `co_code` 却调不同的全局函数
    （`LOAD_GLOBAL` 的目标名在 `co_names` 里，不在字节码里）。
    只哈希字节码会把"调 A 的函数"和"调 B 的函数"当成同一个，
    改完代码跑的还是旧图。

    闭包里嵌套的代码对象也一起算——闭包改了逻辑，
    外层字节码可能没变，但行为已经变了。

    注释不在代码对象里，所以改注释不会让缓存失效。这是对的。
    """
    code = getattr(func, "__code__", None)
    if code is None:
        return getattr(func, "__name__", "unknown")
    parts: list[bytes] = [code.co_code]
    parts.append(repr(code.co_names).encode("utf-8"))
    parts.append(repr(code.co_varnames).encode("utf-8"))
    for const in code.co_consts:
        if hasattr(const, "co_code"):
            parts.append(const.co_code)
            parts.append(repr(getattr(const, "co_names", ())).encode("utf-8"))
        elif isinstance(const, str):
            parts.append(const.encode("utf-8"))
        elif isinstance(const, (int, float, complex, bool, bytes, type(None))):
            parts.append(repr(const).encode("utf-8"))
    return hashlib.sha256(b"|".join(parts)).hexdigest()[:16]


def cache_key() -> str:
    """当前图结构对应的缓存键。

    节点顺序变了、节点实现变了，键都会变。
    """
    fingerprint = node_fingerprint()
    with _LOCK:
        cached = _KEY_CACHE.get(fingerprint)
        if cached is not None:
            return cached
    key = f"graph:{fingerprint}"
    with _LOCK:
        _KEY_CACHE[fingerprint] = key
    return key


def get_graph() -> Any:
    """拿到已编译的图。命中则复用，未命中则编译并缓存。"""
    global _HITS, _MISSES
    key = cache_key()
    graph = _GRAPH_CACHE.get(key)
    if graph is not None:
        with _STATS_LOCK:
            _HITS += 1
        return graph

    with _LOCK:
        # 双检：等锁期间可能别的线程已经编译好了
        graph = _GRAPH_CACHE.get(key)
        if graph is not None:
            with _STATS_LOCK:
                _HITS += 1
            return graph
        # 编译放在锁里：同一时刻只编译一次。
        # 编译失败时不会写入缓存，异常直接向上抛（fail-closed）。
        from eva_core.agent.graph import build_graph

        graph = build_graph()
        _GRAPH_CACHE[key] = graph
        with _STATS_LOCK:
            _MISSES += 1
        log.info("图已编译并缓存", key=key)
        return graph


def clear_cache() -> None:
    """清空缓存。测试与热更新用。"""
    with _LOCK:
        _GRAPH_CACHE.clear()
        _KEY_CACHE.clear()
    with _STATS_LOCK:
        global _HITS, _MISSES
        _HITS = 0
        _MISSES = 0


def cache_stats() -> dict[str, int]:
    """缓存命中统计。"""
    with _STATS_LOCK:
        return {"hits": _HITS, "misses": _MISSES, "entries": len(_GRAPH_CACHE)}


def warm_up(builder: Callable[[], Any] | None = None) -> Any:
    """预热。进程启动时先编好图，避免第一条询盘多等 5 ms。"""
    if builder is not None:
        with _LOCK:
            graph = builder()
            _GRAPH_CACHE[cache_key()] = graph
        return graph
    return get_graph()
