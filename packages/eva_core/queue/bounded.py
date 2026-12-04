"""有界队列。

设计约束（`docs/CONTRACT.md` §1.5 Q-02）：**满了就拒绝，绝不无限堆积**。
一个不设上限的队列在慢消费者场景下会把积压全压在进程内存里——
那只是把"内存常驻"的缺陷换了个位置，没有真正解决背压。
"""

from __future__ import annotations

import queue
import threading
from typing import Any


class QueueFullError(RuntimeError):
    """队列已满，新件无法入队。"""


class BoundedQueue:
    """线程安全的有界 FIFO 队列。

    与 `queue.Queue` 的关键差异：``submit`` 是**非阻塞**的，满时直接返回
    ``False`` 而不是阻塞等待。阻塞等待会把背压变成排队——生产者被挂住，
    积压转移到 HTTP 服务器的请求队列，进程内存虽然不涨，但请求照样丢。
    """

    def __init__(self, maxsize: int) -> None:
        if maxsize <= 0:
            raise ValueError("队列容量必须大于 0")
        self._maxsize = maxsize
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=maxsize)
        self._lock = threading.Lock()
        self._submitted = 0
        self._rejected = 0
        self._peak_depth = 0

    def submit(self, item: Any) -> bool:
        """尝试入队。队列已满时返回 ``False``，**不阻塞、不丢弃已有元素**。"""
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            with self._lock:
                self._rejected += 1
            return False
        with self._lock:
            self._submitted += 1
            self._peak_depth = max(self._peak_depth, self._queue.qsize())
        return True

    def get(self, timeout: float | None = None) -> Any:
        """取一件。超时抛 `queue.Empty`。"""
        return self._queue.get(timeout=timeout)

    def task_done(self) -> None:
        self._queue.task_done()

    def join(self) -> None:
        """等待所有已取出的件被 `task_done` 标记完成。"""
        self._queue.join()

    def qsize(self) -> int:
        return self._queue.qsize()

    def full(self) -> bool:
        return self._queue.full()

    def empty(self) -> bool:
        return self._queue.empty()

    @property
    def maxsize(self) -> int:
        return self._maxsize

    @property
    def submitted(self) -> int:
        """成功入队累计数。"""
        with self._lock:
            return self._submitted

    @property
    def rejected(self) -> int:
        """因队列满被拒绝的累计数。**非零即代表有请求被丢掉，必须告警。**"""
        with self._lock:
            return self._rejected

    @property
    def peak_depth(self) -> int:
        """历史最大队列深度。"""
        with self._lock:
            return self._peak_depth

    def stats(self) -> dict[str, int]:
        """可观测指标，直接进看板与告警。"""
        with self._lock:
            return {
                "depth": self._queue.qsize(),
                "maxsize": self._maxsize,
                "submitted": self._submitted,
                "rejected": self._rejected,
                "peak_depth": self._peak_depth,
            }
