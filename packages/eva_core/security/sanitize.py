"""客户可控字段的净化。

买家姓名、公司名、标题都是客户自己填的：既不可信，也可能藏着指令。
写进草稿之前必须净化。净化规则是「整段保留或整段丢掉」，
不做部分保留——半个名字既读不通，也可能漏掉后半段的指令。
"""

from __future__ import annotations

import re
import unicodedata

from eva_core.guard.g9_injection import contains_injection

MAX_DISPLAY_LEN = 40
_ALLOWED = re.compile(r"[^\w\s'\-.]", re.UNICODE)
_WHITESPACE = re.compile(r"\s+")


def safe_display_name(raw: str) -> str:
    """返回可以安全写进草稿的姓名；不可信时返回空串。"""
    text = unicodedata.normalize("NFKC", raw or "")
    text = "".join(ch for ch in text if ch.isprintable() or ch.isspace())
    text = _ALLOWED.sub("", text)
    text = _WHITESPACE.sub(" ", text).strip()
    if not text or len(text) > MAX_DISPLAY_LEN:
        return ""
    if contains_injection(text):
        return ""
    return text
