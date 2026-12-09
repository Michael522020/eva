#!/usr/bin/env python
# -*- coding: utf-8 -*-
# =====================================================================
# 四层文档一致性校验器（通用模板，来自制造业 RAG 项目实战 v1.6）
#
# 新项目复用步骤（只改"规则区"，不动校验函数）：
#   1. DOCS            —— 文档名 -> 相对路径 映射
#                         · 形态 A（技术方案并入 PRD）：技术方案不再有独立章节规则，
#                           其规则全部迁到 PRD.md 的顺延编号；DOCS 里保留旧文件一行
#                           仅用于"引用存在性"（镜像文件仍会被人引用）
#                         · 形态 B（双文档）：按下方示例两行都给
#   2. EXPECT          —— (文档, 章节) -> 标题必含关键词（防语义错位）
#                         合并后务必把原技术方案条目改成 ("PRD.md", N+偏移)，见
#                         references/methodology.md §15.3
#   3. NUMERIC         —— 数字口径组：(名称, [正则], [文档], 最少出现次数)
#                         合并后同一规则可能出现两条重复登记（一条原属产品篇、
#                         一条原属技术篇）——必须去重，否则"最少出现次数"失效
#   4. DEPRECATED      —— 已废弃表述正则（残留即 FAIL）
#   5. check_counts()  —— 编号体系/关键章节结构检查（按项目改写）
#                        注意里面的 `tech = texts["PRD.md"]` 这类文档变量
#   6. L4 章节号唯一性 —— 无需配置，自动生效（编号允许 4A/4B 字母后缀）
# 用法：python check_docs_consistency.py  （在工作区根目录运行；退出码 0=PASS）
# =====================================================================
"""
Eva V2.0 文档交叉一致性校验器。

四层校验：
  L1 引用存在性   —— 每个 §X.Y 引用必须在目标文档里有对应标题
  L2 语义错位     —— 被引章节标题必须含"预期关键词"，防"引用存在但指向错内容"
  L3 关键数字一致 —— 内存/延迟/阈值/端口/策略数等在各文档必须同一口径（另含废弃表述扫描）
  L4 章节号唯一性 —— 同一文档不得出现两个相同编号（4A/4B 等字母后缀视为独立章节）

用法：
  python scripts/check_docs_consistency.py [--root .]
退出码：0 全通过；1 有 FAIL。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# ---------------------------------------------------------------- 基础配置

DOCS = {
    "PRD.md": "docs/PRD.md",
    "实施计划.md": "docs/实施计划.md",
    "API.md": "docs/API.md",
    "CONTRACT.md": "docs/CONTRACT.md",
    "TEST_REPORT.md": "docs/TEST_REPORT.md",
    "RELEASE_NOTES_v2.0.md": "docs/RELEASE_NOTES_v2.0.md",
    "RELEASE_NOTES_v2.0.2.md": "docs/RELEASE_NOTES_v2.0.2.md",
    "RELEASE_NOTES_v2.1.0.md": "docs/RELEASE_NOTES_v2.1.0.md",
    "RELEASE_NOTES_v2.2.0.md": "docs/RELEASE_NOTES_v2.2.0.md",
    "RELEASE_NOTES_v2.3.0.md": "docs/RELEASE_NOTES_v2.3.0.md",
    "README.md": "README.md",
    "README.zh-CN.md": "README.zh-CN.md",
    "README.zh-TW.md": "README.zh-TW.md",
    "README.fr.md": "README.fr.md",
    "README.es.md": "README.es.md",
    "README.pt-BR.md": "README.pt-BR.md",
    "README.ar.md": "README.ar.md",
    "README.de.md": "README.de.md",
}

HEADING_RE = re.compile(r"^(#{2,5})\s+(\d+(?:\.\d+)*(?:[A-Z](?:\.\d+)*)?)[\.、]?\s*(.*)$")
# 文档名提取引用。字符类必须含数字：RELEASE_NOTES_v2.0.md / RELEASE_NOTES_v2.0.2.md
# 这类带版本号的文件名若不含数字就无法被识别，§ 引用会静默错位到同一文档的旧版本。
DOC_MENTION_RE = re.compile(r"`?([\u4e00-\u9fa5A-Za-z_][\u4e00-\u9fa5A-Za-z_.\-0-9]*\.md)`?")
SEC_REF_RE = re.compile(r"§\s*(\d+(?:\.\d+)*)")
FR_REF_RE = re.compile(r"§\s*(FR-[0-9.]+|NFR-[A-Z]+[0-9]+)")

# 文件名占位/产物示例，不参与"文档引用存在性"校验
# 后三个是提示词方法论附件：章节体系与文档集主线不同（引用的是 P1/P2/P3 提示词文件的章节），
# 不纳入本校验器的章节级检查，只作为附件被提及。
# CHANGE_NOTES_* 是在途改动记录：内部大量跨文档 § 引用，纳入白名单会被要求逐条归属，
# 成本高且无收益——它只作为附件被提及，不参与章节级校验。
SKIP_DOC_TOKENS = ("YYYY", "ragas_", "alembic", "requirements",
                    "prompt_kit", "judge_calibration", "rollout_plan",
                    "CHANGE_NOTES_")

# L2：被引章节必须含的关键词（防语义错位）
# key = (文档, 章节号) -> 标题里至少命中一个词
EXPECT = {
    ("PRD.md", "1.3"): ["竞品"],
    ("PRD.md", "2.2"): ["反目标"],
    ("PRD.md", "4A"): ["旅程"],
    ("PRD.md", "4B"): ["输入", "矩阵"],
    ("PRD.md", "5.1"): ["落差", "核查"],
    ("PRD.md", "7"): ["功能需求"],
    ("PRD.md", "9.1"): ["评测"],
    ("PRD.md", "9.4"): ["延迟", "口径"],
    ("PRD.md", "10.2"): ["容量"],
    ("PRD.md", "11.2"): ["灰度", "门禁"],
    ("PRD.md", "12"): ["备份", "恢复"],
    ("PRD.md", "13"): ["风险"],
    ("PRD.md", "14.2"): ["后续确认"],
    ("PRD.md", "15"): ["决策"],
    ("PRD.md", "16"): ["冷启动", "落地"],
    ("PRD.md", "18.1"): ["选型", "备选"],
    ("PRD.md", "22.1"): ["内存"],
    ("PRD.md", "23.1"): ["表清单"],
    ("PRD.md", "25"): ["可观测"],
    ("PRD.md", "26"): ["参数"],
    ("PRD.md", "28"): ["追溯"],
    ("PRD.md", "29"): ["测试"],
    ("PRD.md", "29.4"): ["压力"],
    ("实施计划.md", "1"): ["阶段总览"],
    ("实施计划.md", "4"): ["依赖"],
    ("实施计划.md", "4.1"): ["前置"],
    ("实施计划.md", "5"): ["Gate"],
    ("实施计划.md", "8"): ["上线清单"],
    ("CONTRACT.md", "1.2"): ["依赖铁律"],
    ("CONTRACT.md", "2.2"): ["并发"],
    ("CONTRACT.md", "3.2"): ["非法迁移"],
    ("CONTRACT.md", "8"): ["权限"],
    ("CONTRACT.md", "9.3"): ["不变量"],
    ("CONTRACT.md", "13"): ["测试"],
    ("CONTRACT.md", "14"): ["速查卡"],
    ("API.md", "1.1"): ["包络"],
    ("API.md", "1.2"): ["错误码"],
    ("API.md", "1.3"): ["权限"],
    ("API.md", "7"): ["幂等"],
    ("API.md", "9"): ["对照", "变更"],
    ("README.md", "2"): ["架构"],
    ("README.md", "9"): ["故障"],
    ("README.md", "12"): ["文档地图"],
    ("README.md", "13"): ["当前状态"],
}

# L3：关键数字 —— (标签, 允许的等价写法, 必须出现的文档, 最小出现次数)
NUMERIC = [
    ("升级项 24 项", [r"24\s*项", r"24\s*upgrades?", r"24\s*items?"], ["PRD.md", "实施计划.md", "README.md"], 1),
    ("红线 12 条", [r"12\s*条", r"12\s*(?:guardrail\s*)?rules?"], ["PRD.md", "CONTRACT.md", "API.md", "README.md"], 1),
    ("业务表 24 张", [r"24\s*张"], ["PRD.md"], 1),
    ("评测 60 条", [r"60\s*条"], ["PRD.md", "实施计划.md"], 1),
    ("合成层 20 条", [r"合成.{0,6}20\s*条"], ["PRD.md", "实施计划.md"], 1),
    ("反向生成层 20 条", [r"反向生成.{0,6}20\s*条"], ["PRD.md", "实施计划.md"], 1),
    ("对抗层 20 条", [r"对抗.{0,8}20\s*条"], ["PRD.md", "实施计划.md"], 1),
    ("确定性断言 24 项", [r"24\s*项[^。|]{0,8}断言", r"断言[^。|]{0,10}24\s*项"], ["PRD.md", "实施计划.md", "API.md"], 1),
    ("判分 5 维", [r"5\s*维", r"五维", r"五个维度"], ["PRD.md", "API.md"], 1),
    ("语种 13 种", [r"13\s*种", r"十三种", r"13\s*(?:verified\s*)?languages?"], ["PRD.md", "README.md", "API.md"], 1),
    ("市场 24 个", [r"24\s*个市场", r"24\s*markets?"], ["PRD.md", "README.md"], 1),
    ("人日 32", [r"32\s*人日"], ["PRD.md", "实施计划.md"], 1),
    ("阶段 M0-M6", [r"M0\s*[–\-~至]\s*M6", r"M0.{0,12}M6"], ["PRD.md", "实施计划.md"], 1),
    ("内存小计 9.7GB", [r"9\.7\s*GB"], ["PRD.md"], 1),
    ("含自托管模型 13.7GB", [r"13\.7\s*GB"], ["PRD.md"], 1),
    ("含宿主开销 17.7GB", [r"17\.7\s*GB"], ["PRD.md"], 1),
    ("API 端口 8000", [r"8000"], ["PRD.md", "API.md", "README.md"], 1),
    ("人审台端口 3000", [r"3000"], ["PRD.md", "README.md"], 1),
    ("数据库端口 5432", [r"5432"], ["PRD.md", "README.md"], 1),
    ("缓存端口 6379", [r"6379"], ["PRD.md", "README.md"], 1),
    ("置信度下限 0.85", [r"0\.85"], ["PRD.md", "API.md", "README.md"], 1),
    ("白名单置信度 0.9", [r"0\.9\b"], ["PRD.md", "API.md", "README.md"], 1),
    ("误放行硬指标 0", [r"误放行.{0,12}\b0\b", r"false pass.{0,24}\b0\b"], ["PRD.md", "README.md"], 1),
    ("误拦率 8%", [r"8\s*%"], ["PRD.md", "README.md"], 1),
    ("语言误判率 1%", [r"1\s*%"], ["PRD.md", "README.md"], 1),
    ("人工修改率 30%", [r"30\s*%"], ["PRD.md", "README.md"], 1),
    ("首次响应 3 分钟", [r"3\s*分钟", r"3\s*minutes?"], ["PRD.md", "README.md"], 1),
    ("端到端 P95 12 秒", [r"12\s*秒", r"12\s*seconds?"], ["PRD.md", "README.md"], 1),
    ("生成 P95 8 秒", [r"8\s*秒"], ["PRD.md"], 1),
    ("打回理由 14 项", [r"14\s*项"], ["PRD.md", "API.md", "CONTRACT.md"], 1),
    ("kill-switch 四维度", [r"四维", r"四个维度"], ["PRD.md", "API.md"], 1),
    ("渠道 3 个", [r"三渠道", r"3\s*个渠道", r"三个渠道", r"three\s+channels?", r"3\s+channels?"], ["PRD.md", "API.md", "README.md"], 1),
    ("L1 RTO 30 分钟", [r"30\s*分钟"], ["PRD.md"], 1),
    ("L1 RPO 15 分钟", [r"15\s*分钟"], ["PRD.md"], 1),
    ("文档版本 v1.0", [r"v1\.0"], ["PRD.md", "README.md"], 1),
    ("提示词版本 draft.j2@2026-12-02", [r"draft\.j2@2026-12-02"], ["PRD.md", "API.md", "README.md"], 1),
    ("本地化 8 步", [r"8\s*步", r"8\s*(?:deterministic\s*)?steps?"], ["PRD.md", "README.md"], 1),
]

# L3b：已废弃表述 —— 不允许残留（出现即为未同步修订）
DEPRECATED = [
    (r"10\.7\s*GB", "旧内存小计（应为 9.7GB）"),
    (r"14\.7\s*GB", "旧内存小计（应为 13.7GB）"),
    (r"18\.7\s*GB", "旧内存小计（应为 17.7GB）"),
    (r"回复率.{0,6}(?:提升|达到|做到|升至|提升至)\s*55\s*%", "竞品口径的回复率不得作为本项目目标"),
]

# ---------------------------------------------------------------- 工具


def load(root: Path) -> dict[str, str]:
    out = {}
    for name, rel in DOCS.items():
        p = root / rel
        if not p.exists():
            print(f"[FAIL] 缺少文档：{rel}")
            sys.exit(1)
        out[name] = p.read_text(encoding="utf-8")
    return out


def build_index(texts: dict[str, str]) -> dict[str, dict[str, str]]:
    """每篇文档：章节号 -> 标题文本"""
    idx: dict[str, dict[str, str]] = {}
    for name, txt in texts.items():
        m: dict[str, str] = {}
        for line in txt.splitlines():
            g = HEADING_RE.match(line.strip())
            if g:
                m[g.group(2)] = g.group(3).strip()
        idx[name] = m
    return idx


def _fr_entry_exists(tok: str, text: str) -> bool:
    """需求编号是否真实存在。三种合法形态：
    ① 表格条目       | FR-11.1.2 | ... |
    ② 章节标题       #### FR-11.1 如何记录
    ③ 层级父编号     子条目 FR-11.1.1 存在即视为 FR-11.1 存在
    """
    p = re.escape(tok)
    if re.search(r"\|\s*" + p + r"(\.[0-9]+)*\s*\|", text):
        return True
    if re.search(r"^#{2,6}\s*" + p + r"[\s.：:]", text, re.M):
        return True
    return False


def resolve_doc(text: str, pos: int, default: str) -> str:
    """§ 前 40 字符内若出现过 `X.md`，则引用归属该文档"""
    window = text[max(0, pos - 40):pos]
    hits = DOC_MENTION_RE.findall(window)
    for h in reversed(hits):
        if h in DOCS:
            return h
    return default


# ---------------------------------------------------------------- 校验


def check_refs(texts, idx):
    fails, warns, total = [], [], 0

    for doc, txt in texts.items():
        for m in SEC_REF_RE.finditer(txt):
            total += 1
            sec = m.group(1)
            target = resolve_doc(txt, m.start(), doc)
            line_no = txt[: m.start()].count("\n") + 1

            if sec not in idx[target]:
                # 允许 "第 8.1 节" 之类不写 § 的情况不计；此处仅 § 引用
                fails.append(
                    f"{doc}:{line_no} 引用 §{sec}（目标 {target}）不存在"
                )
                continue

            title = idx[target][sec]
            expect = EXPECT.get((target, sec))
            if expect and not any(k in title for k in expect):
                fails.append(
                    f"{doc}:{line_no} 语义错位：§{sec} → {target}「{title}」，"
                    f"未含预期关键词 {expect}"
                )

    # FR / NFR 引用：要求同文档内存在该编号条目
    for doc, txt in texts.items():
        for m in FR_REF_RE.finditer(txt):
            tok = m.group(1)
            line_no = txt[: m.start()].count("\n") + 1
            if tok not in txt:
                fails.append(f"{doc}:{line_no} 引用的需求条目 {tok} 在同文档内不存在")
            elif not _fr_entry_exists(tok, txt):
                warns.append(f"{doc}:{line_no} {tok} 未以表格条目形式出现（可能是笔误）")

    # 跨文档文件名引用必须真实存在
    for doc, txt in texts.items():
        for m in DOC_MENTION_RE.finditer(txt):
            name = m.group(1)
            if any(t in name for t in SKIP_DOC_TOKENS):
                continue
            if name not in DOCS:
                line_no = txt[: m.start()].count("\n") + 1
                fails.append(f"{doc}:{line_no} 引用了不存在的文档 {name}")

    return fails, warns, total


def check_numbers(texts):
    fails = []
    for label, patterns, docs, min_hits in NUMERIC:
        for doc in docs:
            txt = texts[doc]
            hits = sum(len(re.findall(p, txt)) for p in patterns)
            if hits < min_hits:
                fails.append(f"数字不一致：{doc} 中缺少「{label}」（期望 ≥{min_hits} 处，实际 {hits}）")
    return fails


def check_deprecated(texts):
    fails = []
    for doc, txt in texts.items():
        for pat, why in DEPRECATED:
            for m in re.finditer(pat, txt):
                line_no = txt[: m.start()].count("\n") + 1
                ctx = txt[max(0, m.start() - 30): m.start() + 40].replace("\n", " ")
                # 修订说明 / 对比论证里允许出现旧方案（属于"已解释的变更"）
                allow_ctx = ("决策", "初版方案", "对比", "适配器", "原方案", "原来的", "已取消", "降级",
                        "现状", "基线", "竞品", "硬编码", "缺口", "升级", "修复", "落差", "核查", "旧")
                if any(k in ctx for k in allow_ctx):
                    continue
                fails.append(f"{doc}:{line_no} 残留已废弃表述「{m.group(0)}」——{why}")
    return fails


def check_counts(texts):
    """Eva V2.0 结构性计数：阶段、升级项、旅程流程图、章节骨架"""
    fails = []
    prd = texts["PRD.md"]
    plan = texts["实施计划.md"]

    # 升级项口径
    for token in ("P0 阻断级", "P1 能力级", "P2 工程质量级", "P3 能力扩展"):
        if token not in prd:
            fails.append(f"PRD.md 缺少升级项分级：{token}")

    # 里程碑阶段码 M0-M6 必须在 PRD 与实施计划中同时出现
    for s in ("M0", "M1", "M2", "M3", "M4", "M5", "M6"):
        if s not in prd:
            fails.append(f"PRD.md 缺少里程碑 {s}")
        if s not in plan:
            fails.append(f"实施计划.md 缺少里程碑 {s}")

    # 用户旅程：§4A 内至少 3 张 mermaid 流程图，且三角色齐备
    j0 = prd.find("## 4A.")
    j1 = prd.find("\n## 5.", j0) if j0 >= 0 else -1
    if j0 < 0 or j1 < 0:
        fails.append("PRD.md 缺少 §4A 用户旅程章节，或其后未紧跟 §5")
    else:
        seg = prd[j0:j1]
        n_flow = seg.count("```mermaid")
        if n_flow < 3:
            fails.append(f"PRD.md §4A 流程图不足（{n_flow} < 3，三种角色各需一张）")
        for role in ("外贸业务员", "销售主管", "合规"):
            if role not in seg:
                fails.append(f"PRD.md §4A 缺少角色旅程：{role}")

    # §4B 输入矩阵五类穷举
    m0 = prd.find("## 4B.")
    m1 = prd.find("\n## 5.", m0) if m0 >= 0 else -1
    if m0 < 0 or m1 < 0:
        fails.append("PRD.md 缺少 §4B 输入全景矩阵")
    else:
        seg = prd[m0:m1]
        for kind in ("正常", "边界", "攻击", "噪音", "情绪"):
            if kind not in seg:
                fails.append(f"PRD.md §4B 缺少输入类别：{kind}")

    # 红线 12 条编号必须齐全（G1-G12）
    for g in range(1, 13):
        if f"G{g}_" not in prd:
            fails.append(f"PRD.md 缺少红线规则 G{g}")

    # API 必须有包络 / 错误码 / 权限点三节
    api = texts["API.md"]
    for sec in ("1.1", "1.2", "1.3"):
        if sec not in api:
            fails.append(f"API.md 缺少 §{sec}")
    # CONTRACT 必须有速查卡
    if "## 14." not in texts["CONTRACT.md"]:
        fails.append("CONTRACT.md 缺少 §14 契约速查卡")
    # README 必须有四张图
    rd = texts["README.md"]
    if rd.count("```mermaid") < 4:
        fails.append(f"README.md mermaid 图不足（{rd.count('```mermaid')} < 4）")
    return fails


ROW_RE = re.compile(r"^\|\s*([^|]+?)\s*\|\s*\*{0,2}\s*([+-]?[0-9.]+)\s*(GB|MB)\s*\*{0,2}\s*\|")

_DUP_HEAD_RE = re.compile(r"^(#{2,5})\s+(\d+(?:\.\d+)*(?:[A-Z](?:\.\d+)*)?)[\.、]?\s*(.*)$")


def check_duplicate_sections(texts):
    """同一文档内章节号不得重复。编号允许字母后缀（4A / 4A.1 / 4B 视为不同章节）。"""
    fails = []
    for doc, txt in texts.items():
        seen: set[str] = set()
        for i, line in enumerate(txt.splitlines(), 1):
            g = _DUP_HEAD_RE.match(line.strip())
            if not g:
                continue
            sec = g.group(2)
            if sec in seen:
                fails.append(f"{doc}:{i} 章节号重复：§{sec} 此前已定义过（本行标题：{g.group(3).strip()}）")
            else:
                seen.add(sec)
    return fails


def check_memory_table(texts):
    """复算 PRD §22.1 内存预算表，确保小计不是拍脑袋写的"""
    fails = []
    lines = texts["PRD.md"].splitlines()
    start = next((i for i, l in enumerate(lines) if l.startswith("| 组件 | 常驻内存")), None)
    if start is None:
        return ["PRD.md 未找到内存预算表（表头 `| 组件 | 常驻内存`）"]

    rows = []
    for line in lines[start + 1:]:
        if not line.startswith("|"):
            break
        m = ROW_RE.match(line)
        if not m:
            continue
        name = m.group(1).strip().strip("*")
        val = float(m.group(2))
        unit = m.group(3)
        rows.append((name, val / 1024 if unit == "MB" else val))

    def pick(exact):
        for n, g in rows:
            if n == exact:
                return g
        return None

    core_names = ("API 服务（2 workers）", "Agent worker（2 进程）", "Postgres 16",
                  "Redis 7", "Console（生产构建）", "观测栈自托管")
    core = [g for n, g in rows if n in core_names]
    sub = pick("小计")
    model = pick("自托管模型（可选）")
    with_model = pick("含自托管模型")
    host = pick("宿主 Docker 开销")
    with_host = pick("含宿主开销")

    if len(core) != len(core_names):
        fails.append(f"内存预算表核心组件行数={len(core)}，应为 {len(core_names)}")
    else:
        total = round(sum(core), 1)
        if abs(total - 9.7) > 0.05:
            fails.append(f"内存预算表核心合计={total}GB，与口径 9.7GB 不符")
    if sub is None or abs(sub - 9.7) > 0.05:
        fails.append(f"内存预算表小计={sub}GB，与口径 9.7GB 不符")
    if model is None or with_model is None:
        fails.append("内存预算表缺自托管模型或含自托管模型行")
    else:
        if abs(with_model - (sub + model)) > 0.05:
            fails.append(f"含自托管模型={with_model}GB，应为小计加模型 {round(sub + model, 1)}GB")
        elif abs(with_model - 13.7) > 0.05:
            fails.append(f"含自托管模型合计={with_model}GB，与口径 13.7GB 不符")
    if host is None or with_host is None:
        fails.append("内存预算表缺宿主开销或含宿主开销行")
    else:
        if abs(with_host - (with_model + host)) > 0.05:
            fails.append(f"含宿主开销={with_host}GB，应为 {round(with_model + host, 1)}GB")
        elif abs(with_host - 17.7) > 0.05:
            fails.append(f"含宿主开销合计={with_host}GB，与口径 17.7GB 不符")
    return fails

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    args = ap.parse_args()
    root = Path(args.root).resolve()

    texts = load(root)
    idx = build_index(texts)

    print("=" * 72)
    print("Eva V2.0 文档交叉一致性校验")
    print("=" * 72)
    for name, txt in texts.items():
        print(f"  {name:<14} {len(txt.splitlines()):>5} 行  {len(idx[name]):>3} 个编号章节")
    print("-" * 72)

    ref_fails, ref_warns, total = check_refs(texts, idx)
    num_fails = check_numbers(texts)
    dep_fails = check_deprecated(texts)
    cnt_fails = check_counts(texts)
    mem_fails = check_memory_table(texts)
    dup_fails = check_duplicate_sections(texts)

    print(f"L1/L2 引用校验：共解析 {total} 处 § 引用")
    print(f"L3  数字校验：{len(NUMERIC)} 组口径 + 内存表复算")
    print("L3b 废弃表述：{0} 条规则".format(len(DEPRECATED)))
    print("L4  章节号唯一性：各文档无重复编号")
    print("-" * 72)

    all_fails = ref_fails + num_fails + dep_fails + cnt_fails + mem_fails + dup_fails
    if ref_warns:
        print("WARN：")
        for w in ref_warns:
            print(f"  ⚠ {w}")
        print()
    if all_fails:
        print(f"FAIL（{len(all_fails)} 项）：")
        for f in all_fails:
            print(f"  ✗ {f}")
        print("=" * 72)
        return 1

    print("PASS：全部校验通过。")
    print("  ✓ 所有 § 引用的目标章节存在")
    print("  ✓ 被引章节标题与预期关键词一致（无语义错位）")
    print("  ✓ 关键数字、端口、策略数在各文档口径统一")
    print("  ✓ 无已废弃方案残留表述")
    print("  ✓ 各文档章节号无重复")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
