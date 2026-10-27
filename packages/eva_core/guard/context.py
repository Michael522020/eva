"""Guard 的只读输入。"""

from __future__ import annotations

from dataclasses import dataclass, field

from eva_core.contracts.models import Citation, CustomerProfile, QuoteRule


@dataclass
class GuardContext:
    draft: str
    language: str
    message_text: str
    citations: list[Citation]
    quotes_by_id: dict[str, QuoteRule]
    cert_names_valid: set[str]
    sku: str | None
    lead_time_days: int | None
    customer: CustomerProfile
    other_names: list[str] = field(default_factory=list)
    profile: dict[str, object] = field(default_factory=dict)
    sanctions_countries: set[str] = field(default_factory=set)
    hs_code: str | None = None
    dual_use_prefixes: list[str] = field(default_factory=list)
