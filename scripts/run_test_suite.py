"""统一测试执行器。

一次跑完四层测试，产出机器可读 JSON，供测试报告引用：
  L1 单元回归    仓库原有 tests/
  L2 安全专项    提示词注入、API 安全、故障注入
  L3 并发专项    幂等、线程安全、上下文隔离
  L4 压力基准    scripts/bench.py 九个场景

用法：
  uv run python scripts/run_test_suite.py                # 全跑
  uv run python scripts/run_test_suite.py --skip-bench    # 跳过压测
  uv run python scripts/run_test_suite.py --junit-dir reports/ci   # 额外产出每层 junit XML
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc

LAYERS = [
    ("L1_baseline", "单元回归", ["tests/test_guards.py", "tests/test_contracts.py", "tests/test_ingest.py", "tests/test_identity.py", "tests/test_localize.py", "tests/test_multilingual.py", "tests/test_retrieval.py", "tests/test_route.py", "tests/test_gate.py", "tests/test_agent_e2e.py", "tests/test_api.py", "tests/test_postgres.py", "tests/test_postgres_repository.py", "tests/test_ci_guard.py"]),
    ("L2_security", "安全专项", ["tests/test_security_injection.py", "tests/test_security_api.py", "tests/test_fault_injection.py"]),
    ("L3_concurrency", "并发专项", ["tests/test_concurrency.py", "tests/test_backpressure.py", "tests/test_backpressure_api.py"]),
]


def _run_pytest(targets: list[str], junit_path: str | None = None) -> dict:
    cmd = [sys.executable, "-m", "pytest", "-q", "--tb=line", "-p", "no:cacheprovider"]
    if junit_path:
        cmd.append(f"--junitxml={junit_path}")
    cmd.extend(targets)
    started = time.perf_counter()
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    duration = time.perf_counter() - started
    tail = (proc.stdout or "").strip().splitlines()
    summary = tail[-1] if tail else ""
    return {
        "returncode": proc.returncode,
        "duration_seconds": round(duration, 2),
        "summary_line": summary,
        "stdout_tail": "\n".join(tail[-25:]),
        "stderr_tail": "\n".join((proc.stderr or "").strip().splitlines()[-15:]),
        "command": " ".join(cmd),
        "junit_xml": junit_path or "",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-bench", action="store_true")
    parser.add_argument("--rounds", type=int, default=200)
    parser.add_argument("--out", default="")
    parser.add_argument(
        "--junit-dir",
        default="",
        help="每层 junit XML 的输出目录。不给则不产出，行为与 v2.1.0 一致。",
    )
    args = parser.parse_args()

    os.environ.setdefault("PYTHONHASHSEED", "0")
    junit_dir = Path(args.junit_dir) if args.junit_dir else None
    if junit_dir is not None:
        junit_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {
        "generated_at": datetime.now(UTC).isoformat(),
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "cpu_count": os.cpu_count(),
        "layers": {},
    }

    total_started = time.perf_counter()
    for key, name, targets in LAYERS:
        print(f"[suite] {key} ({name}) ...", flush=True)
        junit_path = str(junit_dir / f"{key}.xml") if junit_dir is not None else None
        report["layers"][key] = {"name": name, "targets": targets, **_run_pytest(targets, junit_path)}
        print(f"[suite] {key}: {report['layers'][key]['summary_line']}", flush=True)

    if not args.skip_bench:
        print("[suite] L4_bench ...", flush=True)
        started = time.perf_counter()
        cmd = [
            sys.executable,
            str(ROOT / "scripts" / "bench.py"),
            "--rounds",
            str(args.rounds),
        ]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
        bench_path = ""
        for line in (proc.stdout or "").splitlines():
            if line.startswith("{"):
                try:
                    bench_path = json.loads(line).get("out", "")
                except json.JSONDecodeError:
                    pass
        payload = {}
        if bench_path and Path(bench_path).is_file():
            payload = json.loads(Path(bench_path).read_text(encoding="utf-8"))
        report["layers"]["L4_bench"] = {
            "name": "压力基准",
            "duration_seconds": round(time.perf_counter() - started, 2),
            "returncode": proc.returncode,
            "artifact": bench_path,
            "summary": payload,
            "stdout_tail": "\n".join((proc.stdout or "").strip().splitlines()[-20:]),
            "stderr_tail": "\n".join((proc.stderr or "").strip().splitlines()[-15:]),
        }
        print(f"[suite] L4_bench done", flush=True)

    report["total_seconds"] = round(time.perf_counter() - total_started, 2)
    out_dir = ROOT / "evals" / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_path = Path(args.out) if args.out else out_dir / f"test_suite_{stamp}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"out": str(out_path), "total_seconds": report["total_seconds"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
