"""WhatsApp 适配器。发送端是桩，不访问外网。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from eva_core.channels.sign import signature_ok
from eva_core.config import Settings
from eva_core.contracts.models import Channel, InboundMessage, ReplyDecision, Sender, SendResult

UTC = ZoneInfo("UTC")


class WhatsAppAdapter:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def parse(self, raw: dict[str, Any] | str) -> InboundMessage:
        if not isinstance(raw, dict):
            raise TypeError("WhatsApp 载荷必须是 JSON 对象")
        channel_msg_id = str(raw.get("message_id") or "")
        body = str(raw.get("text") or raw.get("body") or "").strip()
        if not channel_msg_id or not body:
            raise ValueError("WhatsApp 载荷缺少 message_id 或正文")
        received = datetime.fromisoformat(str(raw["timestamp"]).replace("Z", "+00:00"))
        if received.tzinfo is None:
            raise ValueError("WhatsApp 时间必须带时区")
        return InboundMessage(
            message_id=InboundMessage.make_id(Channel.whatsapp.value, channel_msg_id),
            channel=Channel.whatsapp,
            channel_msg_id=channel_msg_id,
            channel_thread_id=str(raw.get("thread_id") or "") or None,
            received_at=received.astimezone(UTC),
            sender=Sender(
                name=str(raw.get("contact_name") or "未知买家"),
                email=str(raw.get("email") or f"{raw.get('from', 'unknown')}@whatsapp.local"),
                phone=str(raw.get("from") or "") or None,
                company=str(raw.get("company") or "") or None,
                country_code=str(raw.get("country") or "") or None,
            ),
            body_text=body,
            raw_payload=raw,
            synthetic=bool(raw.get("synthetic", False)),
        )

    def send(self, reply: ReplyDecision) -> SendResult:
        return SendResult(ok=False, channel=Channel.whatsapp, detail="占位渠道，未连接 WhatsApp")

    def verify_signature(self, body: bytes, signature: str | None) -> bool:
        return signature_ok(
            body,
            signature,
            self.settings.whatsapp_app_secret,
            self.settings.allow_unsigned_webhooks,
        )
