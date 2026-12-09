"""应用启动期行为（P-3 增量包，关闭 D-17 / D-19）。

两个必须被锁住的性质：

1. **不预跑样本**（D-19）：默认启动时人审队列不混进假件。
   旧实现无条件把 docs/inbound_samples 的 3 条样本灌进队列，
   运维看到的待审列表里分不清真假。
2. **worker 启停不丢件**（D-17 迁移不能破坏的语义）：
   那些收到 202 的件在队列里等着，进程退出时必须 stop 等它们处理完。

**为什么这里用 `with TestClient(app)`**：
仓库其余 8 处 `TestClient(app)` 都不带 `with`，startup/shutdown 事件
**从未在测试中执行过**——这正是 D-19 长期无人发现的原因。
本文件的用例必须走 lifespan，否则测了个寂寞。
"""

from __future__ import annotations

import warnings

import pytest
from fastapi.testclient import TestClient

from apps.api import main as api_main
from apps.api.main import app, deps


@pytest.fixture
def client() -> TestClient:
    """带 with 的入口，由各用例自己管理生命周期。返回未进入的类实例。"""
    return TestClient(app)


def _pending_count() -> int:
    return deps.repo.count_decisions(only_pending=True)


def test_default_start_does_not_preload_samples(monkeypatch: pytest.MonkeyPatch) -> None:
    """默认配置启动，人审队列不增加——假件不混进真实队列。"""
    monkeypatch.setattr(api_main.settings, "preload_samples", False)
    before = _pending_count()

    with TestClient(app):
        after = _pending_count()

    assert after - before == 0, "默认启动不应预跑样本"


def test_preload_when_explicitly_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """显式打开开关才预跑；能力保留，但不再默认污染队列。"""
    monkeypatch.setattr(api_main.settings, "preload_samples", True)
    before = _pending_count()

    with TestClient(app):
        after = _pending_count()

    added = after - before
    assert added == 3, f"开关打开应预跑 3 条样本，实际 {added}"


def test_worker_starts_and_stops_with_lifespan(monkeypatch: pytest.MonkeyPatch) -> None:
    """worker 在 lifespan 内启动、退出时关停——202 件的语义不能丢。"""
    monkeypatch.setattr(api_main.settings, "preload_samples", False)

    with TestClient(app):
        worker = app.state.worker
        assert worker is not None, "lifespan 启动时必须创建 worker"
        # _threads 是私有属性，但这里是唯一能证明"线程真的起来"的口径；
        # stats()["workers"] 返回的是配置数量，即使线程没起也会报 2。
        assert len(worker._threads) == api_main.settings.queue_workers

        healthz = TestClient(app).get("/healthz")
        assert healthz.status_code == 200
        assert "worker" in healthz.json()["backpressure"]

    # 退出 with 后 worker 已停止，线程被清空
    assert len(worker._threads) == 0, "lifespan 退出必须关停 worker"
    assert worker.stats()["failed"] == 0


def test_no_deprecated_on_event_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    """lifespan 迁移后，启动期不再出现 on_event 的 DeprecationWarning。"""
    monkeypatch.setattr(api_main.settings, "preload_samples", False)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", DeprecationWarning)
        with TestClient(app):
            pass

    stale = [
        str(item.message)
        for item in caught
        if item.category is DeprecationWarning and "on_event is deprecated" in str(item.message)
    ]
    assert not stale, f"仍有废弃 API 警告：{stale}"


def test_lifespan_exception_is_not_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """yield 之前的启动异常必须向上抛，不能被 lifespan 吞掉。

    worker 启动放在 yield 之前是有意的：连不上队列配置就该启动失败，
    而不是"应用起来了但异步件全丢"。
    """
    monkeypatch.setattr(api_main.settings, "preload_samples", False)

    def boom() -> None:
        raise RuntimeError("启动失败")

    monkeypatch.setattr(api_main, "QueueWorker", lambda *args, **kwargs: boom())

    with pytest.raises(RuntimeError, match="启动失败"):
        with TestClient(app):
            pass
    # monkeypatch 在用例结束后统一还原，这里不断言还原时机。
