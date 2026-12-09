# -*- coding: utf-8 -*-
"""P-6 看板验收指标结构（D-10）。

看板此前把「目标值」和「实测值」混在一个 targets 字典里，全部硬编码字符串，
与真实数据无关。PRD.md 用户旅程表「看盘」行要求「指标未采集到时显式显示
数据不足，不用 0 冒充」——本文件锁住这条语义。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from apps.api.main import app
from tests.conftest import auth_headers

# 没有数据源的指标：actual 必须是 None，不能拿 0 冒充。
# 原因见 docs/实施计划.md §9.6.2。
NO_DATA_SOURCE = ("首次响应时长P50", "Guard误放行", "Guard误拦率", "语言误判率")


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def _targets(client: TestClient) -> dict[str, dict[str, object]]:
    body = client.get("/api/dashboard", headers=auth_headers("sales_manager")).json()
    return body["targets"]


def test_every_metric_exposes_target_and_actual(client: TestClient) -> None:
    """每项指标都必须同时给出 target 与 actual，不能只给一个字符串。"""
    targets = _targets(client)
    assert targets, "targets 不应为空"
    for name, entry in targets.items():
        assert set(entry) == {"target", "actual"}, f"{name} 结构不完整：{entry}"
        assert entry["target"], f"{name} 缺少目标值"


def test_metrics_without_data_source_report_none_not_zero(client: TestClient) -> None:
    """无数据源时 actual 必须是 None。

    填 0 会被读成「实测为零」，与「未采集」语义完全不同——PRD 明确禁止。
    """
    targets = _targets(client)
    for name in NO_DATA_SOURCE:
        assert name in targets, f"{name} 应保留在 targets 中"
        assert targets[name]["actual"] is None, (
            f"{name} 无数据源，actual 必须是 None，实际为 {targets[name]['actual']!r}"
        )


def test_competitor_reply_rate_is_not_a_project_target(client: TestClient) -> None:
    """买家回复率是竞品口径，不得作为本项目目标出现在响应里。

    PRD.md 竞品分析一节已判定「借用竞品口径而非自证口径的错误」。
    """
    targets = _targets(client)
    assert "买家回复率" not in targets
    serialized = str(targets)
    assert "55%" not in serialized


def test_edit_rate_actual_matches_the_real_measurement(client: TestClient) -> None:
    """人工修改率是唯一有真实数据源的指标，actual 必须与 edit_rate 一致。"""
    body = client.get("/api/dashboard", headers=auth_headers("sales_manager")).json()
    assert body["targets"]["人工修改率"]["actual"] == body["edit_rate"]


def test_edit_rate_actual_is_none_when_no_feedback_exists(client: TestClient) -> None:
    """没有任何反馈时，人工修改率也必须是 None 而不是 0。"""
    targets = _targets(client)
    assert targets["人工修改率"]["actual"] is None
