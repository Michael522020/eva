"""Webhook 签名。密钥只参与比较，不写日志。"""

from __future__ import annotations

import hashlib
import hmac


def signature_ok(body: bytes, signature: str | None, secret: str, allow_unsigned: bool) -> bool:
    if not secret:
        return allow_unsigned
    if not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    provided = signature.removeprefix("sha256=")
    return hmac.compare_digest(expected, provided)
