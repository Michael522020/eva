"""峰值判定。

`docs/API.md` §7.2：峰值超过 30 条/分钟时，请求转入接入队列，
接入端点返回 HTTP 202 并附 `message_id`。

判定用**滑动窗口计数**：记下最近 `window_seconds` 秒内的到达时间戳，
每次判定时先剪掉窗口外的旧记录，再看窗口内还剩几条。
比固定周期计数准确——固定周期会出现"周期边界双倍"的假峰值，
刚过边界就误判成不忙，请求白白走了异步路径。
"""

from __future__ import annotations

import threading
from collections import deque
from time import monotonic


class PeakDetector:
    """滑动窗口的到达率判定。"""

    def __init__(self, threshold_per_minute: int = 30, window_seconds: float = 60.0) -> None:
        if threshold_per_minute <= 0:
            raise ValueError("峰值阈值必须大于 0")
        if window_seconds <= 0:
            raise ValueError("窗口长度必须大于 0")
        self._threshold = threshold_per_minute
        self._window = window_seconds
        self._arrivals: deque[float] = deque()
        self._lock = threading.Lock()
        self._deferred = 0

    def should_defer(self) -> bool:
        """当前是否处于峰值期。该次调用同时登记本次到达。"""
        now = monotonic()
        with self._lock:
            self._prune(now)
            self._arrivals.append(now)
            count = len(self._arrivals)
            if count >= self._threshold:
                self._deferred += 1
                return True
            return False

    def current_rate(self) -> int:
        """窗口内的到达条数。"""
        now = monotonic()
        with self._lock:
            self._prune(now)
            return len(self._arrivals)

    def _prune(self, now: float) -> None:
        """剪掉窗口外的旧记录。调用方必须已持锁。"""
        cutoff = now - self._window
        while self._arrivals and self._arrivals[0] <= cutoff:
            self._arrivals.popleft()

    @property
    def deferred(self) -> int:
        """被判定为峰值而转入队列的累计数。"""
        with self._lock:
            return self._deferred

    def stats(self) -> dict[str, int | float]:
        with self._lock:
            return {
                "threshold_per_minute": self._threshold,
                "window_seconds": self._window,
                "current_rate": len(self._arrivals),
                "deferred": self._deferred,
            }
