"""依赖声明完整性检查：代码里 import 的东西，必须在 pyproject.toml 里声明过。

**为什么需要这个脚本**

CI 第一次实跑时抓到一个被本机环境掩盖的真实缺陷：`PostgresRepository`
import 了 `psycopg_pool`，而 `pyproject.toml` 只声明了 `psycopg[binary]`——
`pool` 这个 extra 没写。本机之所以能跑，是因为虚拟环境里恰好装上了
`psycopg-pool`（可能是别的包带进来的）。

这种缺陷在开发机上完全看不出来：**venv 里有什么就能 import 什么**。
但按声明装依赖的部署环境会直接 `ModuleNotFoundError`，而且只在真正
调用 Postgres 仓储时才炸。

这个脚本把"本机碰巧有"变成"声明里必须有"。

用法：
    python scripts/check_deps_declared.py
"""

from __future__ import annotations

import ast
import sys
import tomllib
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 本项目自己的模块，不算第三方依赖
PROJECT_MODULES = {"eva_core", "eva_evals", "apps"}

# 只扫生产代码。tests/ 允许 import 声明外的可选包（比如探测性 import）
SCAN_DIRS = ["packages", "apps"]


def _declared() -> tuple[set[str], dict[str, set[str]]]:
    """从 pyproject.toml 读出声明的分布名，以及每个分布声明的 extras。

    返回 (直接声明的分布名, 分布名 -> extras 集合)。
    """
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    names: set[str] = set()
    extras: dict[str, set[str]] = {}

    groups = [data.get("project", {}).get("dependencies", [])]
    for group in data.get("dependency-groups", {}).values():
        groups.append(group)

    for group in groups:
        for raw in group:
            spec = raw.strip()
            if not spec or spec.startswith("#"):
                continue
            # 形如 `psycopg[binary,pool]>=3.2`
            name = spec.split("[", 1)[0].strip()
            base = name.split(";", 1)[0].strip()
            base = base.split("=", 1)[0].split(">", 1)[0].split("<", 1)[0].split("!", 1)[0].strip()
            if not base:
                continue
            names.add(base.lower().replace("_", "-"))
            if "[" in spec:
                inner = spec.split("[", 1)[1].split("]", 1)[0]
                found = {e.strip().lower() for e in inner.split(",") if e.strip()}
                extras.setdefault(base.lower().replace("_", "-"), set()).update(found)
    return names, extras


def _extra_provides(dist_name: str, extras: set[str]) -> set[str]:
    """某个分布的这些 extra 会额外安装哪些分布。

    例如 psycopg 的 `pool` extra 会带出 `psycopg-pool`。
    读的是已安装元数据里的 Requires-Dist，标记形如
    `psycopg-pool>=3.2; extra == "pool"`。
    """
    provided: set[str] = set()
    try:
        meta = metadata.metadata(dist_name)
    except metadata.PackageNotFoundError:
        return provided
    for req in meta.get_all("Requires-Dist") or []:
        if "extra ==" not in req:
            continue
        for extra in extras:
            if f'extra == "{extra}"' in req or f"extra == '{extra}'" in req:
                dep = req.split(";", 1)[0].strip()
                dep_name = dep.split("[", 1)[0]
                for sep in (">=", "<=", "==", "!=", ">", "<", "~="):
                    if sep in dep_name:
                        dep_name = dep_name.split(sep, 1)[0]
                dep_name = dep_name.strip()
                if dep_name:
                    provided.add(dep_name.lower().replace("_", "-"))
    return provided


def _imported_modules() -> dict[str, list[str]]:
    """扫描生产代码里 import 的所有顶层模块名。

    返回 (模块名 -> 出现该 import 的文件列表)。
    """
    found: dict[str, list[str]] = {}
    for rel in SCAN_DIRS:
        base = ROOT / rel
        if not base.is_dir():
            continue
        for py in base.rglob("*.py"):
            try:
                tree = ast.parse(py.read_text(encoding="utf-8"), filename=str(py))
            except SyntaxError as exc:
                print(f"[FAIL] {py.relative_to(ROOT)} 语法错误：{exc}")
                raise SystemExit(1) from exc
            for node in ast.walk(tree):
                names: list[str] = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    if node.level and node.level > 0:
                        continue  # 相对导入
                    if node.module:
                        names = [node.module]
                for full in names:
                    top = full.split(".")[0]
                    if not top or top in PROJECT_MODULES:
                        continue
                    rel_path = str(py.relative_to(ROOT)).replace("\\", "/")
                    found.setdefault(top, [])
                    if rel_path not in found[top]:
                        found[top].append(rel_path)
    return found


def main() -> int:
    stdlib = set(sys.stdlib_module_names)
    declared, extras = _declared()

    # 直接声明的分布 + 通过 extra 带出的分布
    covered = set(declared)
    for dist, names in extras.items():
        covered |= _extra_provides(dist, names)

    mapping = metadata.packages_distributions()
    imported = _imported_modules()

    failures: list[str] = []
    unresolved: list[str] = []

    for module, files in sorted(imported.items()):
        if module in stdlib:
            continue
        dists = mapping.get(module, [])
        if not dists:
            unresolved.append(f"{module}（{files[0]}）—— 找不到对应分布，按可选依赖处理")
            continue
        if any(d.lower().replace("_", "-") in covered for d in dists):
            continue
        failures.append(
            f"模块 `{module}` 由分布 {dists} 提供，但 pyproject.toml 未声明"
            f"（出现在 {', '.join(files[:3])}）"
        )

    print("=" * 70)
    print("依赖声明完整性检查")
    print("=" * 70)
    print(f"pyproject 直接声明的分布：{len(declared)} 个")
    print(f"含 extra 带出的分布    ：{len(covered)} 个")
    print(f"生产代码 import 的模块  ：{len(imported)} 个")
    print("-" * 70)

    if unresolved:
        print(f"[提示] {len(unresolved)} 个 import 找不到对应分布（按可选依赖处理）：")
        for item in unresolved:
            print(f"  - {item}")

    if failures:
        print(f"[FAIL] {len(failures)} 个第三方 import 未在 pyproject.toml 中声明：")
        for item in failures:
            print(f"  - {item}")
        print()
        print("修复方式：在 pyproject.toml 的 dependencies 或 dependency-groups 里补上对应包。")
        print("注意 extra 语义——`psycopg[binary]` 不含 `psycopg-pool`，要写 `psycopg[binary,pool]`。")
        print("=" * 70)
        return 1

    print("[PASS] 生产代码的第三方 import 全部有声明")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
