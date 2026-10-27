"""渠道适配器协议。"""

from __future__ import annotations

from typing import Protocol

from eva_core.contracts.models import InboundMessage, ReplyDecision, SendResult


class ChannelAdapter(Protocol):
    def parse(self, raw: dict[str, object] | str) -> InboundMessage:
        """把渠道原始载荷解析成入站消息。"""

    def send(self, reply: ReplyDecision) -> SendResult:
        """发送回复。测试与占位模式不得访问外网。"""

    def verify_signature(self, body: bytes, signature: str | None) -> bool:
        """校验 webhook 签名。"""
