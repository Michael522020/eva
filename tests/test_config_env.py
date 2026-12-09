"""环境变量绑定（P-4 增量包，关闭 D-20）。

**为什么必须有这个文件**：修复前 `Settings` 没有 `env_prefix`，
文档里写的 11 个 `EVA_*` 变量中 10 个完全无效——
`EVA_REPOSITORY=postgres` 实际读到 `memory`，照文档配置生产会
**静默跑在内存模式**，直接违背契约 R-07。

这些用例逐个把文档变量注入环境，断言 Settings 真的读到它。
不用 pytest 的 monkeypatch 单进程做法——Settings 在模块导入时
可能被别处实例化过，用 subprocess 隔离最干净。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# (环境变量名, Settings 字段名, 注入值, 期望读到的值)
DOCUMENTED_VARS = [
    ("EVA_REPOSITORY", "repository_backend", "postgres", "postgres"),
    ("EVA_API_TOKENS", "eva_api_tokens", {"tok-a": "admin"}, {"tok-a": "admin"}),
    ("EVA_MAX_CONCURRENT_MESSAGES", "max_concurrent_messages", "16", 16),
    ("EVA_QUEUE_MAXSIZE", "queue_maxsize", "2000", 2000),
    ("EVA_QUEUE_WAIT_SECONDS", "queue_wait_seconds", "9", 9.0),
    ("EVA_QUEUE_WORKERS", "queue_workers", "4", 4),
    ("EVA_PEAK_THRESHOLD_PER_MINUTE", "peak_threshold_per_minute", "99", 99),
    ("EVA_DB_POOL_SIZE", "db_pool_size", "33", 33),
    ("EVA_DB_CONNECT_TIMEOUT", "db_connect_timeout", "7.5", 7.5),
    ("EVA_PRELOAD_SAMPLES", "preload_samples", "true", True),
]

_PROBE = (
    "import json,sys;"
    "from eva_core.config import Settings;"
    "print(json.dumps(Settings().model_dump()[sys.argv[1]], default=str))"
)


def _read_in_subprocess(env_name: str, field: str, value: object) -> object:
    """在干净子进程里读 Settings，避免进程内状态污染。"""
    raw = json.dumps(value) if isinstance(value, dict) else str(value)
    env = dict(os.environ)
    # 清掉所有其他 EVA_ 变量，只留被测的这一个，避免互相干扰
    for key in list(env):
        if key.startswith("EVA_") and key != env_name:
            env.pop(key, None)
    env[env_name] = raw
    result = subprocess.run(
        [sys.executable, "-c", _PROBE, field],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        env=env,
        timeout=30,
    )
    assert result.returncode == 0, f"子进程失败：{result.stderr[:300]}"
    return json.loads(result.stdout.strip())


@pytest.mark.parametrize(
    "env_name,field,value,expected", DOCUMENTED_VARS,
    ids=[item[0] for item in DOCUMENTED_VARS],
)
def test_documented_env_var_takes_effect(
    env_name: str, field: str, value: object, expected: object
) -> None:
    """文档里写的每个 EVA_* 变量都必须真的生效。"""
    assert _read_in_subprocess(env_name, field, value) == expected


def test_no_double_prefix_for_eva_api_tokens() -> None:
    """字段名自带 eva_，不能因为 env_prefix 变成 EVA_EVA_API_TOKENS。"""
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("EVA_"):
            env.pop(key, None)
    env["EVA_EVA_API_TOKENS"] = '{"wrong":"admin"}'
    result = subprocess.run(
        [sys.executable, "-c", _PROBE, "eva_api_tokens"],
        capture_output=True, text=True, cwd=str(ROOT), env=env, timeout=30,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout.strip()) == {}, "双重前缀不应生效"


def test_legacy_unprefixed_webhook_vars_still_work() -> None:
    """渠道密钥这两个变量文档口径本来就不带 EVA_，必须保持兼容。

    回归背景：加 env_prefix 后忘了给它们加 alias，导致
    `ALIBABA_WEBHOOK_SECRET` 读不到 → 所有 webhook 请求 401，
    全量回归挂了 15 条。这条用例专门锁住这个坑。
    """
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("EVA_") or key in ("ALIBABA_WEBHOOK_SECRET", "ALLOW_UNSIGNED_WEBHOOKS"):
            env.pop(key, None)
    env["ALIBABA_WEBHOOK_SECRET"] = "test-webhook-secret"
    env["ALLOW_UNSIGNED_WEBHOOKS"] = "false"

    probe = (
        "import json,sys;from eva_core.config import Settings;"
        "print(json.dumps(Settings().model_dump()[sys.argv[1]]))"
    )
    for field, expected in [
        ("alibaba_webhook_secret", "test-webhook-secret"),
        ("allow_unsigned_webhooks", False),
    ]:
        result = subprocess.run(
            [sys.executable, "-c", probe, field],
            capture_output=True, text=True, cwd=str(ROOT), env=env, timeout=30,
        )
        assert result.returncode == 0
        assert json.loads(result.stdout.strip()) == expected


def test_legacy_unprefixed_var_no_longer_works() -> None:
    """无前缀写法不再生效——这是有意的，文档从未承诺过它。"""
    env = dict(os.environ)
    for key in list(env):
        if key.startswith("EVA_") or key == "REPOSITORY_BACKEND":
            env.pop(key, None)
    env["REPOSITORY_BACKEND"] = "postgres"
    result = subprocess.run(
        [sys.executable, "-c", _PROBE, "repository_backend"],
        capture_output=True, text=True, cwd=str(ROOT), env=env, timeout=30,
    )
    assert result.returncode == 0
    assert json.loads(result.stdout.strip()) == "memory"
