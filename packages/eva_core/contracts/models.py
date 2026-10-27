"""Pydantic v2 数据契约。字段名英文，说明中文。"""

from __future__ import annotations

import hashlib
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class Channel(str, Enum):
    alibaba = "alibaba"
    email = "email"
    whatsapp = "whatsapp"
    webform = "webform"


class Intent(str, Enum):
    price = "price"
    sample = "sample"
    spec = "spec"
    moq = "moq"
    leadtime = "leadtime"
    payment = "payment"
    shipping = "shipping"
    complaint = "complaint"
    after_sales = "after_sales"
    partnership = "partnership"
    non_business = "non_business"


class LeadTier(str, Enum):
    A = "A"
    B = "B"
    C = "C"
    D = "D"


class Action(str, Enum):
    auto_send = "auto_send"
    review = "review"
    escalate_human = "escalate_human"
    reject = "reject"


class AttachmentRef(BaseModel):
    """附件只存引用，不存二进制。"""

    storage_key: str = Field(description="对象存储键")
    filename: str = Field(description="原始文件名")
    mime: str = Field(description="MIME 类型")


class Sender(BaseModel):
    name: str = Field(description="发件人姓名")
    email: str = Field(description="发件人邮箱")
    phone: str | None = Field(default=None, description="电话")
    company: str | None = Field(default=None, description="公司名")
    country_code: str | None = Field(default=None, description="ISO 国家代码")
    language_hint: str | None = Field(default=None, description="渠道给出的语言提示")


class InboundMessage(BaseModel):
    message_id: str = Field(description="全局幂等键，sha256 前 32 位")
    channel: Channel
    channel_msg_id: str = Field(description="渠道原始消息号")
    channel_thread_id: str | None = Field(default=None, description="线程号，用于互斥锁")
    received_at: datetime = Field(description="收到时间，必须带时区")
    sender: Sender
    body_text: str = Field(description="清洗后的纯文本")
    raw_payload: dict[str, Any] = Field(description="原始载荷，原样保留")
    subject: str | None = None
    body_html: str | None = None
    attachments: list[AttachmentRef] = Field(default_factory=list)
    source_form_fields: dict[str, str] | None = Field(default=None, description="表单原始键值")
    secondary_languages: list[str] = Field(default_factory=list, description="混合文本中的次语言")
    detected_language: str | None = None
    synthetic: bool = Field(default=False, description="是否来自占位样本")

    @field_validator("received_at")
    @classmethod
    def _require_tz(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("received_at 必须带时区")
        return value

    @staticmethod
    def make_id(channel: str, channel_msg_id: str) -> str:
        digest = hashlib.sha256(f"{channel}:{channel_msg_id}".encode("utf-8")).hexdigest()
        return digest[:32]


class CustomerFlags(BaseModel):
    sanctions_hit: bool = False
    blacklist_hit: bool = False
    bec_risk: bool = False


class CustomerHistory(BaseModel):
    inquiry_count: int = 0
    order_count: int = 0
    gmv_usd: Decimal = Decimal("0")
    last_contact_at: datetime | None = None

    @field_validator("last_contact_at")
    @classmethod
    def _tz(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("last_contact_at 必须带时区")
        return value


class CustomerProfile(BaseModel):
    customer_id: str = Field(description="客户编号，可为临时编号")
    country_code: str
    tier: LeadTier = Field(description="询盘分级，不是客户等级价")
    is_new: bool
    language_pref: str
    timezone: str = Field(description="IANA 时区")
    currency_pref: str
    incoterm_pref: str | None = None
    flags: CustomerFlags
    history: CustomerHistory
    company_name: str | None = None
    domain: str | None = None
    owner_sales: str | None = None
    account_tier: str | None = Field(
        default=None,
        description="客户等级价。空表示未知，不得拿询盘分级代替",
    )


class ProductSKU(BaseModel):
    sku: str
    name_i18n: dict[str, str]
    specs: dict[str, str]
    moq: int
    lead_time_days: int | None = Field(default=None, description="无来源则为空，禁止猜交期")
    hs_code: str
    packaging: str
    synthetic: bool = False


class QuoteRule(BaseModel):
    id: str
    sku: str
    customer_tier: str = Field(description="报价表上的客户等级")
    qty_min: int
    qty_max: int
    incoterm: str
    currency: str
    unit_price: Decimal
    floor_price: Decimal
    valid_until: datetime
    is_expired: bool = False
    synthetic: bool = False

    @field_validator("valid_until")
    @classmethod
    def _tz(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("valid_until 必须带时区")
        return value

    @model_validator(mode="after")
    def _floor(self) -> QuoteRule:
        if self.floor_price > self.unit_price:
            raise ValueError("底价不能高于单价")
        if self.qty_min > self.qty_max:
            raise ValueError("数量区间下限不能大于上限")
        return self

    @property
    def band_key(self) -> tuple[str, str, int, int, str, str]:
        return (
            self.sku,
            self.customer_tier,
            self.qty_min,
            self.qty_max,
            self.incoterm,
            self.currency,
        )


class Certification(BaseModel):
    sku: str
    cert_name: str
    cert_no: str
    valid_until: datetime
    scope: str = ""
    is_expired: bool = False
    synthetic: bool = False

    @field_validator("valid_until")
    @classmethod
    def _tz(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("valid_until 必须带时区")
        return value


class Citation(BaseModel):
    source_type: Literal["quote", "sku", "cert", "kb"]
    source_id: str = Field(description="具体记录编号")
    quote: str = Field(description="被引用的原值，价格必须与表内完全一致")


class ReplyDecision(BaseModel):
    message_id: str
    action: Action
    language: str
    draft_text: str
    confidence: float = Field(ge=0, le=1)
    reason: str
    citations: list[Citation]
    missing_info: list[str]
    risk_flags: list[str]
    intent: Intent | None = None
    tier: LeadTier | None = None
    score_reasons: list[str] = Field(default_factory=list)
    localize_trace: list[dict[str, str]] = Field(default_factory=list)
    prompt_version: str
    model_name: str
    draft_html: str | None = None
    synthetic: bool = False

    @model_validator(mode="after")
    def _auto_send_guard(self) -> ReplyDecision:
        if self.action == Action.auto_send and self.risk_flags:
            raise ValueError("存在红线标记时不允许 auto_send")
        return self


class GuardResult(BaseModel):
    passed: bool
    flag: str
    detail: str


class SendResult(BaseModel):
    ok: bool
    channel: Channel
    detail: str
    attempts: int = 1


class GlossaryEntry(BaseModel):
    term: str
    do_not_translate: bool
    translations: dict[str, str] = Field(default_factory=dict)
    synthetic: bool = False


class ReviewFeedback(BaseModel):
    id: int | None = None
    message_id: str
    reviewer: str
    action: Literal["accept", "edit", "regenerate", "escalate", "spam"]
    draft_original: str
    draft_final: str | None = None
    edit_diff: str | None = None
    reject_reason: str | None = None
    language: str
    intent: str
    prompt_version: str
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def _tz(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("created_at 必须带时区")
        return value

    @field_validator("reject_reason")
    @classmethod
    def _reason(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return value
        allowed = {
            "价格报错",
            "价格不该报",
            "交期不实",
            "认证说错",
            "语气不当",
            "敬语错误",
            "漏答客户问题",
            "答非所问",
            "太长",
            "CTA 不清",
            "术语翻错",
            "单位换算错",
            "不该自动回复",
            "其他",
        }
        if value not in allowed:
            raise ValueError("reject_reason 不在固定枚举内")
        return value
