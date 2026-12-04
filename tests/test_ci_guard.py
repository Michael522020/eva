"""CI 守卫脚本自身的测试。

守卫的价值全在"能抓住假绿"。所以这里不只测它 PASS 的路径，
更要测它**能不能失败**——如果守卫对任何输入都返回 0，它就是废的。
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.ci_guard import main  # noqa: E402

PG_MODULE = "tests.test_postgres_repository"


@pytest.fixture
def junit_dir():
    """临时目录。

    刻意**不用** pytest 的 `tmp_path` fixture：某些环境会给 pytest 挂删除钩子，
    在 Windows 上把临时目录移入回收站失败后会反复重试，把这 9 条纯逻辑测试
    从 0.65 秒拖成 90 秒。CI 跑在干净的 Linux runner 上没有这个问题，
    但本机复现不该为此多付两分钟。
    """
    path = Path(tempfile.mkdtemp(prefix="eva_ci_guard_"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _write_junit(directory: Path, cases: list[tuple[str, str, str]], name: str = "layer.xml") -> Path:
    """写一个 junit XML。cases 是 (classname, 用例名, 状态) 三元组，状态取 passed/skipped/failure/error。"""
    lines = ['<?xml version="1.0" encoding="utf-8"?>', "<testsuites>"]
    for classname, case_name, status in cases:
        lines.append(f'  <testsuite name="suite" tests="1">')
        lines.append(f'    <testcase classname="{classname}" name="{case_name}" time="0.1">')
        if status == "skipped":
            lines.append("      <skipped/>")
        elif status == "failure":
            lines.append("      <failure message=\"boom\">boom</failure>")
        elif status == "error":
            lines.append("      <error message=\"boom\">boom</error>")
        lines.append("    </testcase>")
        lines.append("  </testsuite>")
    lines.append("</testsuites>")
    path = directory / name
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _pg_cases(count: int, status: str = "passed") -> list[tuple[str, str, str]]:
    return [(PG_MODULE, f"test_pg_{i}", status) for i in range(count)]


def _run(monkeypatch: pytest.MonkeyPatch, directory: Path, expect_pg: int = 16) -> int:
    monkeypatch.setattr(
        sys,
        "argv",
        ["ci_guard.py", "--junit-dir", str(directory), "--expect-pg-cases", str(expect_pg)],
    )
    return main()


def test_all_passed_is_green(junit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cases = [("tests.test_x", f"test_{i}", "passed") for i in range(5)] + _pg_cases(16)
    _write_junit(junit_dir, cases)
    assert _run(monkeypatch, junit_dir) == 0


def test_skipped_case_is_caught(junit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """核心场景：有用例被跳过 → 守卫必须失败。

    "全部跳过"时 pytest 的退出码是 0，光看退出码会显示全绿。
    """
    cases = [("tests.test_x", "test_ok", "passed")] + _pg_cases(16)
    cases.append(("tests.test_x", "test_skipped", "skipped"))
    _write_junit(junit_dir, cases)
    assert _run(monkeypatch, junit_dir) == 1


def test_pg_cases_skipped_is_caught(junit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Postgres 集成用例整体被跳过 → 守卫必须失败。"""
    cases = [("tests.test_x", "test_ok", "passed")] + _pg_cases(16, status="skipped")
    _write_junit(junit_dir, cases)
    assert _run(monkeypatch, junit_dir) == 1


def test_pg_cases_missing_is_caught(junit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """PG 集成用例数量不足（数据库没起来导致没收集到）→ 守卫必须失败。"""
    cases = [("tests.test_x", f"test_{i}", "passed") for i in range(10)] + _pg_cases(3)
    _write_junit(junit_dir, cases)
    assert _run(monkeypatch, junit_dir) == 1


def test_failure_is_caught(junit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cases = [("tests.test_x", "test_bad", "failure")] + _pg_cases(16)
    _write_junit(junit_dir, cases)
    assert _run(monkeypatch, junit_dir) == 1


def test_error_is_caught(junit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cases = [("tests.test_x", "test_err", "error")] + _pg_cases(16)
    _write_junit(junit_dir, cases)
    assert _run(monkeypatch, junit_dir) == 1


def test_empty_directory_is_caught(junit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """一条用例都没有 → 守卫必须失败（测试根本没跑起来）。"""
    assert _run(monkeypatch, junit_dir) == 1


def test_missing_directory_is_caught(junit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _run(monkeypatch, junit_dir / "nope") == 1


def test_broken_xml_is_caught(junit_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (junit_dir / "broken.xml").write_text("<testsuites><unclosed>", encoding="utf-8")
    assert _run(monkeypatch, junit_dir) == 1
