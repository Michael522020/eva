"""运行配置。阈值放在这里，不写进 prompt。"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from eva_core.logging import get_logger

log = get_logger("eva.config")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    triage_model: str = "gpt-4o-mini"
    draft_model: str = "gpt-4o"
    judge_model: str = "gpt-4o"

    database_url: str = "postgresql://eva:eva@localhost:5432/eva"
    redis_url: str = "redis://localhost:6379/0"

    # 仓储实现。postgres 不可达时进程启动失败，不静默退回内存（契约 R-07）。
    repository_backend: str = "memory"
    db_pool_size: int = Field(default=20, ge=1, le=100)
    db_connect_timeout: float = Field(default=5.0, gt=0)

    # 背压参数（契约 Q-01~Q-06）。
    # 模型并发上限默认 8，与契约 §2.2 并发矩阵一致；
    # 闸门容量必须与模型并发一致，否则排队请求会在模型层二次堆积。
    max_concurrent_messages: int = Field(default=8, ge=1, le=256)
    queue_maxsize: int = Field(default=1000, ge=1, le=100000)
    queue_wait_seconds: float = Field(default=5.0, gt=0)
    queue_workers: int = Field(default=2, ge=1, le=32)
    # 峰值转异步的阈值（条/分钟）。对齐 API.md §7.2 的 30 条/分钟。
    peak_threshold_per_minute: int = Field(default=30, ge=1, le=100000)

    auto_send_enabled: bool = False
    auto_send_min_confidence: float = 0.85
    synthetic_data: bool = True
    # 接入端点默认必须验签。密钥没配时一律拒绝服务（fail-closed），
    # 不允许「本地联调方便」把生产也一起放开。
    allow_unsigned_webhooks: bool = False
    alibaba_webhook_secret: str = ""
    whatsapp_app_secret: str = ""
    # 令牌到角色的映射，JSON 格式：{"<token>": "<role>"}。
    # 只从环境变量注入（A-05）。不配置就是没人能通过业务接口，默认拒绝。
    eva_api_tokens: dict[str, str] = {}

    langfuse_host: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

    imap_host: str = ""
    imap_username: str = ""
    imap_password: str = ""

    verified_languages: str = "de,en,pt-BR,es,fr,ar,ja,ko,ru,tr"
    prompt_version: str = "draft.j2@2026-10-27"
    data_dir: str = "data"
    samples_dir: str = "docs/inbound_samples"

    auto_send_whitelist_intents: str = "spec,moq,shipping"
    auto_send_min_orders: int = 1
    auto_send_min_inquiries: int = 5
    auto_send_whitelist_confidence: float = 0.9

    im_send_hour_start: int = Field(default=8, ge=0, le=23)
    im_send_hour_end: int = Field(default=20, ge=0, le=23)

    def verified_language_set(self) -> set[str]:
        return {item.strip() for item in self.verified_languages.split(",") if item.strip()}

    def whitelist_intents(self) -> set[str]:
        return {item.strip() for item in self.auto_send_whitelist_intents.split(",") if item.strip()}

    def force_auto_send_off(self) -> bool:
        """占位数据或总开关关闭时，不允许自动发送。"""
        if self.synthetic_data:
            return True
        return not self.auto_send_enabled


def load_settings() -> Settings:
    settings = Settings()
    if settings.synthetic_data and settings.auto_send_enabled:
        log.warning("[SYNTHETIC DATA] 占位数据模式强制关闭 auto_send")
        settings.auto_send_enabled = False
    return settings
