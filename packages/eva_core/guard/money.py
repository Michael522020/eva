"""从草稿里识别带币种的金额。天数和型号不算价格。"""

from __future__ import annotations

import re
from decimal import Decimal

CURRENCIES = (
    "USD|EUR|CNY|GBP|BRL|AED|SAR|JPY|KRW|INR|TRY|VND|THB|IDR|NGN|ZAR|PLN|AUD|CAD"
)
NUMBER = r"\d+(?:[.,]\d{3})*(?:[.,]\d{2})"
PRICE_RE = re.compile(
    rf"(?:(?P<cur1>{CURRENCIES})\s*(?P<num1>{NUMBER})|(?P<num2>{NUMBER})\s*(?P<cur2>{CURRENCIES}))"
)


def parse_number(raw: str) -> Decimal:
    text = raw.strip()
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    return Decimal(text)


def find_prices(text: str) -> list[tuple[Decimal, str]]:
    found: list[tuple[Decimal, str]] = []
    for match in PRICE_RE.finditer(text):
        currency = match.group("cur1") or match.group("cur2")
        number = match.group("num1") or match.group("num2")
        found.append((parse_number(number), currency))
    return found
