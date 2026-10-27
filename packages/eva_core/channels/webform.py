"""独立站表单适配器。接口完整，发送端是桩。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from eva_core.contracts.models import Channel, InboundMessage, ReplyDecision, Sender, SendResult

UTC = ZoneInfo("UTC")


class WebformAdapter:
    def parse(self, raw: dict[str, Any] | str) -> InboundMessage:
        if not isinstance(raw, dict):
            raise TypeError("表单载荷必须是 JSON 对象")
        channel_msg_id = str(raw.get("form_id") or "")
        body = str(raw.get("message") or "").strip()
        if not channel_msg_id or not body:
            raise ValueError("表单载荷缺少 form_id 或正文")
        received = datetime.fromisoformat(str(raw["submitted_at"]).replace("Z", "+00:00"))
        if received.tzinfo is None:
            raise ValueError("表单时间必须带时区")
        fields = {str(key): str(value) for key, value in raw.items()}
        return InboundMessage(
            message_id=InboundMessage.make_id(Channel.webform.value, channel_msg_id),
            channel=Channel.webform,
            channel_msg_id=channel_msg_id,
            received_at=received.astimezone(UTC),
            sender=Sender(
                name=str(raw.get("name") or "未知买家"),
                email=str(raw.get("email") or ""),
                company=str(raw.get("company") or "") or None,
                country_code=str(raw.get("country") or "") or None,
                phone=str(raw.get("phone") or "") or None,
            ),
            body_text=body,
            raw_payload=raw,
            source_form_fields=fields,
            synthetic=bool(raw.get("synthetic", False)),
        )

    def send(self, reply: ReplyDecision) -> SendResult:
        return SendResult(ok=False, channel=Channel.webform, detail="占位渠道，未连接独立站")

    def verify_signature(self, body: bytes, signature: str | None) -> bool:
        return True
