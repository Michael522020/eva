"""阿里国际站 webhook 适配器。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from eva_core.channels.sign import signature_ok
from eva_core.config import Settings
from eva_core.contracts.models import AttachmentRef, Channel, InboundMessage, ReplyDecision, Sender, SendResult

UTC = ZoneInfo("UTC")


class AlibabaAdapter:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def parse(self, raw: dict[str, Any] | str) -> InboundMessage:
        if not isinstance(raw, dict):
            raise TypeError("阿里国际站载荷必须是 JSON 对象")
        channel_msg_id = str(raw.get("inquiry_id") or raw.get("message_id") or "")
        body = str(raw.get("content") or raw.get("body") or "").strip()
        if not channel_msg_id or not body:
            raise ValueError("阿里国际站载荷缺少 inquiry_id 或正文")
        received = _parse_time(str(raw.get("sent_time") or raw.get("date") or ""))
        form = raw.get("form_fields") or {}
        form_fields = {str(key): str(value) for key, value in form.items()} if isinstance(form, dict) else None
        attachments = [
            AttachmentRef(storage_key=str(item["storage_key"]), filename=str(item["filename"]), mime=str(item["mime"]))
            for item in raw.get("attachments", [])
            if isinstance(item, dict)
        ]
        return InboundMessage(
            message_id=InboundMessage.make_id(Channel.alibaba.value, channel_msg_id),
            channel=Channel.alibaba,
            channel_msg_id=channel_msg_id,
            channel_thread_id=str(raw.get("thread_id") or "") or None,
            received_at=received,
            sender=Sender(
                name=str(raw.get("buyer_name") or "未知买家"),
                email=str(raw.get("buyer_email") or ""),
                company=str(raw.get("buyer_company") or "") or None,
                country_code=str(raw.get("buyer_country") or "") or None,
                phone=str(raw.get("buyer_phone") or "") or None,
            ),
            body_text=body,
            raw_payload=raw,
            subject=str(raw.get("subject") or "") or None,
            attachments=attachments,
            source_form_fields=form_fields,
            synthetic=bool(raw.get("synthetic", False)),
        )

    def send(self, reply: ReplyDecision) -> SendResult:
        return SendResult(ok=False, channel=Channel.alibaba, detail="占位渠道，未连接阿里国际站")

    def verify_signature(self, body: bytes, signature: str | None) -> bool:
        return signature_ok(
            body,
            signature,
            self.settings.alibaba_webhook_secret,
            self.settings.allow_unsigned_webhooks,
        )


def _parse_time(value: str) -> datetime:
    if not value:
        raise ValueError("缺少发送时间")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("发送时间必须带时区")
    return parsed.astimezone(UTC)
