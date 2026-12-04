"""并发许可闸门。

设计约束（`docs/CONTRACT.md` §1.5）：
- Q-01 同一时刻在处理的询盘数不得超过闸门容量
- Q-02 拿不到许可时必须**拒绝并告警**，不得无限等待
- Q-03 等待上限必须有超时值，超时即拒绝
- Q-05 闸门容量默认值必须与并发限制矩阵中的"模型并发 8"一致
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator


class GateRejected(RuntimeError):
    """闸门拒绝：并发已满且等待超时。"""

    def __init__(self, message: str, *, wait_seconds: float, limit: int) -> None:
        super().__init__(message)
        self.wait_seconds = wait_seconds
        self.limit = limit


class ConcurrencyGate:
    """并发许可闸门：容量即允许的同时处理数。

    用法::

        with gate.slot():
            do_the_work()
    """

    def __init__(self, limit: int, *, wait_seconds: float) -> None:
        if limit <= 0:
            raise ValueError("闸门容量必须大于 0")
        if wait_seconds < 0:
            raise ValueError("等待上限不能为负")
        self._limit = limit
        self._wait_seconds = wait_seconds
        self._semaphore = threading.Semaphore(limit)
        self._lock = threading.Lock()
        self._in_flight = 0
        self._peak_in_flight = 0
        self._rejected = 0
        self._waited_ms_total = 0.0

    @contextmanager
    def slot(self) -> Iterator[None]:
        """占用一个处理许可。拿不到就抛 `GateRejected`，**不无限等待**。"""
        acquired = self._semaphore.acquire(timeout=self._wait_seconds)
        if not acquired:
            with self._lock:
                self._rejected += 1
            raise GateRejected(
                "并发已满，处理队列无法及时消化，请稍后重试",
                wait_seconds=self._wait_seconds,
                limit=self._limit,
            )
        try:
            with self._lock:
                self._in_flight += 1
                self._peak_in_flight = max(self._peak_in_flight, self._in_flight)
            yield
        finally:
            with self._lock:
                self._in_flight -= 1
            self._semaphore.release()

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def wait_seconds(self) -> float:
        return self._wait_seconds

    @property
    def in_flight(self) -> int:
        with self._lock:
            return self._in_flight

    @property
    def peak_in_flight(self) -> int:
        with self._lock:
            return self._peak_in_flight

    @property
    def rejected(self) -> int:
        """被闸门拒绝的累计数。**非零即代表有请求被拒，必须告警。**"""
        with self._lock:
            return self._rejected

    def stats(self) -> dict[str, int | float]:
        """可观测指标，直接进看板与告警。"""
        with self._lock:
            return {
                "in_flight": self._in_flight,
                "limit": self._limit,
                "peak_in_flight": self._peak_in_flight,
                "rejected": self._rejected,
                "wait_seconds": self._wait_seconds,
            }
