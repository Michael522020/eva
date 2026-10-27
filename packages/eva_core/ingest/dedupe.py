"""幂等键与线程锁。Redis 不可用时退回进程内存储，并写明降级。"""

from __future__ import annotations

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
    def __init__(self) -> None:
        self.messages: set[str] = set()
        self.threads: set[str] = set()

    def claim_message(self, message_id: str, ttl_seconds: int = MESSAGE_TTL) -> bool:
        del ttl_seconds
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
        self.threads.add(thread_id)
        return True

    def release_thread(self, thread_id: str) -> None:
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
