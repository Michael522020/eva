"""重排。没有外部模型时用词面重合，保留前 5 条并带 source_id。"""

from __future__ import annotations

import re

from eva_core.contracts.models import Citation


def _tokens(text: str) -> set[str]:
    return {token.lower() for token in re.findall(r"\w+", text) if len(token) > 1}


def rerank(query: str, candidates: list[Citation], limit: int = 5) -> list[Citation]:
    if len(candidates) <= limit:
        return candidates
    query_tokens = _tokens(query)
    scored = sorted(
        candidates,
        key=lambda item: len(query_tokens & _tokens(item.quote + " " + item.source_id)),
        reverse=True,
    )
    return scored[:limit]
