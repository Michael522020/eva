"""队列消费者。

承接峰值期转入队列的询盘：正常路径同步处理并返回决策，
峰值期超出并发容量时转入队列，由后台 worker 异步消化（`docs/API.md` §7.2）。
"""

from __future__ import annotations

import threading
from typing import Any, Callable

from eva_core.logging import get_logger
from eva_core.queue.bounded import BoundedQueue

log = get_logger("eva.queue")


class QueueWorker:
    """从有界队列取件并交给处理函数。

    worker 自身不吞异常：处理失败写日志并计数，让调用方通过
    ``stats()`` 看到失败数，而不是让件静默消失。
    """

    def __init__(
        self,
        queue_: BoundedQueue,
        handler: Callable[[Any], None],
        *,
        count: int = 2,
        name: str = "eva-queue-worker",
    ) -> None:
        if count <= 0:
            raise ValueError("worker 数量必须大于 0")
        self._queue = queue_
        self._handler = handler
        self._count = count
        self._name = name
        self._threads: list[threading.Thread] = []
        self._stopping = threading.Event()
        self._lock = threading.Lock()
        self._processed = 0
        self._failed = 0

    def start(self) -> None:
        """启动 worker 线程。重复调用是安全的。"""
        if self._threads:
            return
        self._stopping.clear()
        for index in range(self._count):
            thread = threading.Thread(
                target=self._loop,
                name=f"{self._name}-{index}",
                daemon=True,
            )
            thread.start()
            self._threads.append(thread)
        log.info("队列消费者已启动", workers=self._count, maxsize=self._queue.maxsize)

    def _loop(self) -> None:
        while not self._stopping.is_set():
            try:
                item = self._queue.get(timeout=0.2)
            except Exception:  # queue.Empty 以及任何取件异常
                continue
            try:
                self._handler(item)
            except Exception as exc:
                with self._lock:
                    self._failed += 1
                log.error("队列件处理失败", error=type(exc).__name__)
            else:
                with self._lock:
                    self._processed += 1
            finally:
                self._queue.task_done()

    def stop(self, timeout: float = 5.0) -> None:
        """停止 worker 并等待在途件处理完（上限 `timeout` 秒）。"""
        self._stopping.set()
        for thread in self._threads:
            thread.join(timeout=timeout)
        self._threads.clear()
        log.info("队列消费者已停止", processed=self._processed, failed=self._failed)

    @property
    def processed(self) -> int:
        with self._lock:
            return self._processed

    @property
    def failed(self) -> int:
        with self._lock:
            return self._failed

    def stats(self) -> dict[str, int]:
        return {
            "workers": self._count,
            "processed": self.processed,
            "failed": self.failed,
        }
