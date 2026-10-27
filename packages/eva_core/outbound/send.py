"""发送失败按 1 秒、4 秒、16 秒重试，超过进入死信。"""

from __future__ import annotations

from collections.abc import Callable

from eva_core.contracts.models import ReplyDecision, SendResult

DELAYS = (1, 4, 16)


def deliver(
    send: Callable[[ReplyDecision], SendResult],
    reply: ReplyDecision,
    sleep: Callable[[float], None],
) -> SendResult:
    last: SendResult | None = None
    for attempt in range(1, 4):
        try:
            result = send(reply)
        except Exception as exc:
            result = SendResult(ok=False, channel=reply_channel(reply), detail=f"exception:{type(exc).__name__}", attempts=attempt)
        result.attempts = attempt
        if result.ok:
            return result
        last = result
        if attempt < 3:
            sleep(DELAYS[attempt - 1])
    assert last is not None
    return last


def reply_channel(reply: ReplyDecision):
    from eva_core.contracts.models import Channel

    del reply
    return Channel.email
