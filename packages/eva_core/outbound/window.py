"""即时通讯只在客户当地 08:00–20:00 发送。邮件不受此限制。"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from eva_core.contracts.models import Channel


def in_send_window(
    *,
    channel: Channel,
    timezone_name: str,
    now: datetime,
    start_hour: int,
    end_hour: int,
    urgent: bool,
) -> bool:
    if urgent or channel == Channel.email:
        return True
    if channel not in {Channel.whatsapp}:
        return True
    local = now.astimezone(ZoneInfo(timezone_name))
    return start_hour <= local.hour < end_hour
