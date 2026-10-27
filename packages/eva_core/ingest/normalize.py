"""入站文本清洗：HTML、引用、签名、NFKC、超长截断。"""

from __future__ import annotations

import re
import unicodedata
from html.parser import HTMLParser

TOKEN_LIMIT = 3000
KEY_HINT = re.compile(
    r"(EVA-SYN-[A-Z0-9-]+|\d+\s*(pcs|pieces|stück|stueck|peças|pecas|dias|days|tage|天))",
    re.IGNORECASE,
)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def html_to_text(raw: str) -> str:
    parser = _TextExtractor()
    parser.feed(raw)
    parser.close()
    return " ".join(part.strip() for part in parser.parts if part.strip())


def strip_quotes(text: str) -> str:
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(">"):
            continue
        if re.match(r"^On .+ wrote:$", stripped):
            break
        lines.append(line)
    return "\n".join(lines)


def strip_signature(text: str) -> str:
    cut = re.split(r"\n--\s*\n", text, maxsplit=1)
    body = cut[0]
    body = re.split(r"\nSent from my (iPhone|iPad|Huawei|Android)\s*$", body, maxsplit=1)[0]
    return body.strip()


def truncate(text: str, limit: int = TOKEN_LIMIT) -> str:
    tokens = text.split()
    if len(tokens) <= limit:
        return text
    head = " ".join(tokens[:limit])
    paragraphs = re.split(r"\n\s*\n", text)
    kept = [paragraph for paragraph in paragraphs if KEY_HINT.search(paragraph)]
    extra = "\n\n".join(paragraph for paragraph in kept if paragraph not in head)
    if extra:
        return head + "\n\n" + extra
    return head


def normalize_text(text: str, html: str | None = None) -> str:
    source = html_to_text(html) if html else text
    cleaned = strip_signature(strip_quotes(source))
    cleaned = unicodedata.normalize("NFKC", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return truncate(cleaned)
