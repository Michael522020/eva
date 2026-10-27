"""按客户限制发送频率。"""

from __future__ import annotations


class MemoryRateLimit:
    def __init__(self, limit: int = 20) -> None:
        self.limit = limit
        self.counts: dict[str, int] = {}

    def allow(self, customer_id: str) -> bool:
        current = self.counts.get(customer_id, 0)
        if current >= self.limit:
            return False
        self.counts[customer_id] = current + 1
        return True
