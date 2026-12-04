"""幂等键与线程锁。Redis 不可用时退回进程内存储，并写明降级。

进程内实现必须自己保证原子性：同一 message_id 并发到达时只能有一个赢家。
早期实现是「先查后写」的 check-then-add，两条字节码之间存在窗口，
并发下同一条消息会被处理多次。现在改成双检锁：
快路径在锁外读一次（只影响性能，不影响正确性），
真正的判定与登记在锁内一次完成，中间没有可切开的窗口。
"""

from __future__ import annotations

import threading
from typing import Protocol

from eva_core.logging import get_logger

log = get_logger("eva.dedupe")
MESSAGE_TTL = 72 * 60 * 60
THREAD_TTL = 120


class DedupeStore(Protocol):
    def claim_message(self, message_id: str, ttl_seconds: int = MESSAGE_TTL) -> bool: ...

    def acquire_thread(self, thread_id: str, ttl_seconds: int = THREAD_TTL) -> bool: ...

    def release_thread(self, thread_id: str) -> None: ...


class MemoryDedupe:
    """进程内去重存储。幂等判定与登记在锁内原子完成。"""

    def __init__(self) -> None:
        self.messages: set[str] = set()
        self.threads: set[str] = set()
        self._lock = threading.Lock()

    def claim_message(self, message_id: str, ttl_seconds: int = MESSAGE_TTL) -> bool:
        del ttl_seconds
        # 快路径：已授予过的直接拒绝，不进临界区。
        # 这一行是并发测试的对齐点，所有线程都会先经过它再进入临界区。
        if message_id in self.messages:
            return False
        with self._lock:
            # 锁内复查：判定与登记是同一个原子步骤，不再有 check-then-add 窗口
            if message_id in self.messages:
                return False
            self.messages.add(message_id)
            return True

    def acquire_thread(self, thread_id: str, ttl_seconds: int = THREAD_TTL) -> bool:
        del ttl_seconds
        if not thread_id:
            return True
        if thread_id in self.threads:
            return False
        with self._lock:
            if thread_id in self.threads:
                return False
            self.threads.add(thread_id)
            return True

    def release_thread(self, thread_id: str) -> None:
        with self._lock:
            self.threads.discard(thread_id)


class RedisDedupe:
    def __init__(self, client: object) -> None:
        self.client = client

    def claim_message(self, message_id: str, ttl_seconds: int = MESSAGE_TTL) -> bool:
        created = self.client.set(f"eva:msg:{message_id}", "1", nx=True, ex=ttl_seconds)
        return bool(created)

    def acquire_thread(self, thread_id: str, ttl_seconds: int = THREAD_TTL) -> bool:
        if not thread_id:
            return True
        created = self.client.set(f"eva:lock:thread:{thread_id}", "1", nx=True, ex=ttl_seconds)
        return bool(created)

    def release_thread(self, thread_id: str) -> None:
        if thread_id:
            self.client.delete(f"eva:lock:thread:{thread_id}")


def build_dedupe(redis_url: str) -> DedupeStore:
    try:
        import redis

        client = redis.Redis.from_url(redis_url, socket_connect_timeout=0.3, socket_timeout=0.3)
        client.ping()
        log.info("去重使用 Redis")
        return RedisDedupe(client)
    except Exception as exc:
        log.warning("Redis 不可用，去重降级为进程内存储", error=type(exc).__name__)
        return MemoryDedupe()
