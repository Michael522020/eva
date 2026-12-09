"""运行配置。阈值放在这里，不写进 prompt。"""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from eva_core.logging import get_logger

log = get_logger("eva.config")


class Settings(BaseSettings):
    # 所有环境变量统一带 EVA_ 前缀（文档口径，见 docs/API.md）。
    # 之前没配前缀时 pydantic 按字段名匹配，文档里写的 EVA_* 全部无效——
    # 例如 EVA_REPOSITORY=postgres 实际读到 memory，静默违背契约 R-07。
    model_config = SettingsConfigDict(env_file=".env", env_prefix="EVA_", extra="ignore")

    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    triage_model: str = "gpt-4o-mini"
    draft_model: str = "gpt-4o"
    judge_model: str = "gpt-4o"

    database_url: str = "postgresql://eva:eva@localhost:5432/eva"
    redis_url: str = "redis://localhost:6379/0"

    # 仓储实现。postgres 不可达时进程启动失败，不静默退回内存（契约 R-07）。
    # 文档口径是 EVA_REPOSITORY（不是 EVA_REPOSITORY_BACKEND），显式钉住别名。
    repository_backend: str = Field(default="memory", validation_alias="EVA_REPOSITORY")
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
    #
    # 这两个变量文档口径本来就不带 EVA_ 前缀（ALIBABA_WEBHOOK_SECRET /
    # ALLOW_UNSIGNED_WEBHOOKS），加 env_prefix 后会读不到，导致签名密钥
    # 变空、所有 webhook 请求 401。用 alias 显式钉住，保持向后兼容。
    allow_unsigned_webhooks: bool = Field(
        default=False, validation_alias="ALLOW_UNSIGNED_WEBHOOKS"
    )
    alibaba_webhook_secret: str = Field(
        default="", validation_alias="ALIBABA_WEBHOOK_SECRET"
    )
    whatsapp_app_secret: str = ""
    # 令牌到角色的映射，JSON 格式：{"<token>": "<role>"}。
    # 只从环境变量注入（A-05）。不配置就是没人能通过业务接口，默认拒绝。
    # 字段名自带 eva_，加 env_prefix 后会变成 EVA_EVA_API_TOKENS，
    # 显式钉住别名保持文档口径 EVA_API_TOKENS 不变。
    eva_api_tokens: dict[str, str] = Field(
        default_factory=dict, validation_alias="EVA_API_TOKENS"
    )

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

    # 启动时是否把 docs/inbound_samples 预跑进人审队列。
    # 默认关闭（D-19）：预跑会把假件混进真实待审队列，
    # 运维看到的队列里分不清哪些是真实询盘。演示环境显式打开即可。
    preload_samples: bool = False

    auto_send_whitelist_intents: str = "spec,moq,shipping"
    auto_send_min_orders: int = 1
    auto_send_min_inquiries: int = 5
    auto_send_whitelist_confidence: float = 0.9

    # 路由产出的置信度（D-16）。
    # 此前写死为 0.9 / 0.6，而 0.9 恰好等于上面的白名单阈值，
    # 导致「tier A + 有单价」的件白名单置信度条件必然通过，形同虚设。
    # 取 0.92 让两者不再是同一个数；放行行为不变（0.92 仍高于阈值）。
    # 真正的置信度需等 Q-05 模型选型后改为模型输出——属业务方输入，不得代填。
    confidence_grounded_tier_a: float = 0.92
    confidence_ungrounded: float = 0.60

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
