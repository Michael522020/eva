"""邮件适配器：解析 JSON 样本与 MIME，IMAP 轮询可注入连接。"""

from __future__ import annotations

import email
import imaplib
from datetime import datetime
from email.message import Message
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from eva_core.contracts.models import Channel, InboundMessage, ReplyDecision, Sender, SendResult

UTC = ZoneInfo("UTC")


class ImapClient(Protocol):
    def login(self, user: str, password: str) -> object: ...

    def select(self, mailbox: str) -> object: ...

    def search(self, charset: str | None, criteria: str) -> tuple[str, list[bytes]]: ...

    def fetch(self, num: str, parts: str) -> tuple[str, list[tuple[bytes, bytes]]]: ...

    def logout(self) -> object: ...


class EmailAdapter:
    def parse(self, raw: dict[str, Any] | str) -> InboundMessage:
        if isinstance(raw, str):
            parsed = email.message_from_string(raw)
            return self._from_mime(parsed, raw)
        channel_msg_id = str(raw.get("message_id") or "")
        body = str(raw.get("body") or raw.get("text") or "").strip()
        if not channel_msg_id or not body:
            raise ValueError("邮件载荷缺少 message_id 或正文")
        received = datetime.fromisoformat(str(raw["date"]).replace("Z", "+00:00"))
        if received.tzinfo is None:
            raise ValueError("邮件时间必须带时区")
        return InboundMessage(
            message_id=InboundMessage.make_id(Channel.email.value, channel_msg_id),
            channel=Channel.email,
            channel_msg_id=channel_msg_id,
            channel_thread_id=str(raw.get("thread_id") or "") or None,
            received_at=received.astimezone(UTC),
            sender=Sender(
                name=str(raw.get("from_name") or "未知买家"),
                email=str(raw.get("from_email") or ""),
                company=str(raw.get("company") or "") or None,
                country_code=str(raw.get("country") or "") or None,
            ),
            body_text=body,
            body_html=str(raw.get("html") or "") or None,
            raw_payload=raw,
            subject=str(raw.get("subject") or "") or None,
            synthetic=bool(raw.get("synthetic", False)),
        )

    def _from_mime(self, parsed: Message, raw_text: str) -> InboundMessage:
        channel_msg_id = parsed.get("Message-ID", "").strip()
        if not channel_msg_id:
            raise ValueError("MIME 缺少 Message-ID")
        body = ""
        if parsed.is_multipart():
            for part in parsed.walk():
                if part.get_content_type() == "text/plain":
                    payload = part.get_payload(decode=True)
                    if isinstance(payload, bytes):
                        body = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                        break
        else:
            payload = parsed.get_payload(decode=True)
            if isinstance(payload, bytes):
                body = payload.decode(parsed.get_content_charset() or "utf-8", errors="replace")
        received = datetime.now(UTC)
        date_header = parsed.get("Date")
        if date_header:
            parsed_date = email.utils.parsedate_to_datetime(date_header)
            received = parsed_date if parsed_date.tzinfo else parsed_date.replace(tzinfo=UTC)
        name, address = email.utils.parseaddr(parsed.get("From", ""))
        return InboundMessage(
            message_id=InboundMessage.make_id(Channel.email.value, channel_msg_id),
            channel=Channel.email,
            channel_msg_id=channel_msg_id,
            received_at=received.astimezone(UTC),
            sender=Sender(name=name or "未知买家", email=address),
            body_text=body.strip(),
            raw_payload={"mime": raw_text},
            subject=parsed.get("Subject"),
        )

    def send(self, reply: ReplyDecision) -> SendResult:
        return SendResult(ok=False, channel=Channel.email, detail="占位渠道，未连接 SMTP")

    def verify_signature(self, body: bytes, signature: str | None) -> bool:
        return True

    def poll(self, client: ImapClient, username: str, password: str, mailbox: str = "INBOX") -> list[InboundMessage]:
        """轮询 IMAP。调用方必须传入已 mock 的连接，本函数不创建真实套接字。"""
        client.login(username, password)
        client.select(mailbox)
        status, data = client.search(None, "UNSEEN")
        messages: list[InboundMessage] = []
        if status != "OK":
            client.logout()
            return messages
        ids = data[0].split() if data and data[0] else []
        for item in ids:
            fetched = client.fetch(item.decode(), "(RFC822)")
            payload = fetched[1][0][1]
            text = payload.decode("utf-8", errors="replace")
            messages.append(self.parse(text))
        client.logout()
        return messages
