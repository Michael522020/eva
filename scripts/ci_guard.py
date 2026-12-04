"""CI 守卫：解析 junit XML，断言测试**真的跑了**，而不是"绿着跳过"。

**为什么需要这个脚本**

`tests/test_postgres_repository.py` 的夹具在没有可用 PostgreSQL 时会**整体 skip**，
而 pytest 对"全部跳过"返回的退出码是 **0**（绿灯）。也就是说：

    数据库没起来 → 16 条集成用例被跳过 → 退出码 0 → CI 显示全绿 → 什么都没测

这是 CI 最危险的假绿形态，光看退出码完全发现不了。本脚本从 junit XML 里
读出**每一条用例的真实状态**，把"被跳过"变成显式失败。

用法：
    python scripts/ci_guard.py --junit-dir reports/ci --expect-pg-cases 16

退出码 0 表示全部断言通过；非 0 表示至少一条断言失败，CI 会红。
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

PG_MODULE = "tests.test_postgres_repository"


def _collect(junit_dir: Path) -> tuple[dict, list[str]]:
    """汇总 junit 目录里的所有用例。

    返回 (统计字典, 失败明细列表)。
    """
    stats = {
        "files": 0,
        "total": 0,
        "passed": 0,
        "skipped": 0,
        "failed": 0,
        "errored": 0,
        "pg_total": 0,
        "pg_skipped": 0,
        "pg_failed": 0,
    }
    problems: list[str] = []
    for xml_path in sorted(junit_dir.glob("*.xml")):
        stats["files"] += 1
        try:
            root = ET.parse(xml_path).getroot()
        except ET.ParseError as exc:
            problems.append(f"{xml_path.name}：junit XML 解析失败 —— {exc}")
            continue
        # junit XML 根可能是 <testsuite> 或 <testsuites>
        suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
        for suite in suites:
            for case in suite.iter("testcase"):
                stats["total"] += 1
                cls = case.get("classname", "")
                name = case.get("name", "?")
                skipped = case.find("skipped") is not None
                failed = case.find("failure") is not None
                errored = case.find("error") is not None
                if skipped:
                    stats["skipped"] += 1
                elif failed:
                    stats["failed"] += 1
                elif errored:
                    stats["errored"] += 1
                else:
                    stats["passed"] += 1
                if cls == PG_MODULE:
                    stats["pg_total"] += 1
                    if skipped:
                        stats["pg_skipped"] += 1
                    if failed or errored:
                        stats["pg_failed"] += 1
                    if skipped or failed or errored:
                        problems.append(f"PG 集成用例未真跑：{cls}::{name}")
    return stats, problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--junit-dir", required=True)
    parser.add_argument(
        "--expect-pg-cases",
        type=int,
        default=16,
        help="Postgres 集成用例的期望条数（少于该数说明没真跑）",
    )
    parser.add_argument(
        "--allow-skipped",
        type=int,
        default=0,
        help="允许被跳过的用例总数上限。当前口径是 0——任何跳过都要暴露出来",
    )
    args = parser.parse_args()

    junit_dir = Path(args.junit_dir)
    if not junit_dir.is_dir():
        print(f"[FAIL] junit 目录不存在：{junit_dir}")
        return 1

    stats, problems = _collect(junit_dir)

    print("=" * 70)
    print("CI 守卫：测试真实性检查")
    print("=" * 70)
    print(f"junit 文件数   ：{stats['files']}")
    print(f"用例总数       ：{stats['total']}")
    print(f"  通过         ：{stats['passed']}")
    print(f"  跳过         ：{stats['skipped']}")
    print(f"  失败         ：{stats['failed']}")
    print(f"  错误         ：{stats['errored']}")
    print(f"PG 集成用例    ：{stats['pg_total']} 条（跳过 {stats['pg_skipped']}，失败 {stats['pg_failed']}）")
    print("-" * 70)

    failures: list[str] = list(problems)

    if stats["total"] == 0:
        failures.append("junit 里一条用例都没有——测试根本没跑")
    if stats["failed"] or stats["errored"]:
        failures.append(f"存在失败/错误用例：failed={stats['failed']} error={stats['errored']}")
    if stats["skipped"] > args.allow_skipped:
        failures.append(
            f"被跳过的用例有 {stats['skipped']} 条，超过允许上限 {args.allow_skipped}"
            "——跳过等于没测，当前口径要求全跑"
        )
    if stats["pg_total"] < args.expect_pg_cases:
        failures.append(
            f"Postgres 集成用例只有 {stats['pg_total']} 条，少于期望的 {args.expect_pg_cases} 条"
            "——多半是数据库没起来导致整体跳过"
        )
    if stats["pg_skipped"] > 0:
        failures.append(
            f"Postgres 集成用例有 {stats['pg_skipped']} 条被跳过——数据库没真跑起来"
        )

    if failures:
        print("[FAIL] 守卫未通过：")
        for item in failures:
            print(f"  - {item}")
        print("=" * 70)
        return 1

    print("[PASS] 全部用例真跑，无跳过、无失败")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
