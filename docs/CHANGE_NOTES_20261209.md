# 变更说明：P-3 启动净化 + D-20 环境变量前缀修复（文档口径同步）

| 项目 | 内容 |
|---|---|
| 变更日期 | 2026-12-09 |
| 基线版本 | `v2.2.0`（tag → peel `3e5ef81`） |
| 变更性质 | **在途改动，尚未 commit / push / 发版**；本说明描述工作区当前状态 |
| 涵盖范围 | P-3 增量包（lifespan 迁移与启动净化）+ D-20 专项（环境变量前缀修复）+ 8 语言文档口径同步 |
| 代码回归 | **245 passed / 0 failed，33.50 s** |
| 文档门禁 | `scripts/check_docs_consistency.py` **PASS**（211 处 § 引用、37 组数字口径、章节唯一性） |
| 依赖声明 | `scripts/check_deps_declared.py` **PASS**（43 个生产 import 全部有声明） |

---

## 1. 一句话概括

在 `v2.2.0` 基线上完成两项修复：**启动期行为净化**（关闭预跑样本污染、迁掉废弃 API）与**环境变量前缀修复**（文档写的 11 个 `EVA_*` 变量中 10 个原本完全不生效），并把 8 语言 README 与测试报告的口径统一到 245 条用例、20 项缺陷、14 道闸门。

**仍不放行上线**——阻塞项已从代码安全性转为业务输入缺失：Q-01~Q-08 需业务方提供真实数据与凭据，P-4~P-6 三项工程债可独立推进。

---

## 2. 代码改动

### 2.1 `apps/api/main.py`（+50 / −21 行）

| 改动 | 说明 |
|---|---|
| 删除两个 `@app.on_event` | `startup` / `shutdown` 均已废弃，测试期每次报 `DeprecationWarning`（D-17） |
| 新增 `lifespan` 上下文管理器 | worker 在 `yield` **之前**启动、在 `finally` 里 `stop(timeout=5.0)` 关停 |
| 预跑样本改为显式开关 | 原先无条件把 `docs/inbound_samples` 灌进人审队列，假件与真实询盘混在一起（D-19）；现由 `settings.preload_samples` 控制，默认 `false` |
| `app.router.lifespan_context = lifespan` | **后置挂载**：`lifespan` 依赖下方定义的 `_process_queued`，无法前移到 `app = FastAPI()` 之前；走 `router.lifespan_context` 而非重建 app，避免动其他已注册中间件 |

worker 启停语义必须原样保留——注释已写明：不停的话进程退出时队列里未处理的件直接消失，而那些件渠道已经收到 202、以为处理了。

### 2.2 `packages/eva_core/config.py`（+31 / −9 行）

| 改动 | 说明 |
|---|---|
| `model_config` 加 `env_prefix="EVA_"` | 此前无前缀，pydantic 按**字段名**匹配环境变量，文档里写的 `EVA_*` 全部无效 |
| `repository_backend` 加 `validation_alias="EVA_REPOSITORY"` | 文档口径是 `EVA_REPOSITORY`，按字段名会变成 `EVA_REPOSITORY_BACKEND` |
| `eva_api_tokens` 加 `validation_alias="EVA_API_TOKENS"` | 字段名自带 `eva_`，加前缀后会要求 `EVA_EVA_API_TOKENS`（双重前缀） |
| 两个渠道密钥字段加 alias 保持无前缀 | `ALIBABA_WEBHOOK_SECRET` / `ALLOW_UNSIGNED_WEBHOOKS` 文档口径本就不带 `EVA_`，加前缀后会读不到 |
| `eva_api_tokens` 改 `default_factory=dict` | 修正可变默认值 |
| 新增 `preload_samples: bool = False` | P-3 的预跑开关 |

### 2.3 新增测试文件

| 文件 | 用例数 | 覆盖 |
|---|---|---|
| `tests/test_lifespan.py` | 5 | 默认不预跑、开关打开才预跑、worker 启停、无废弃警告、lifespan 异常不吞 |
| `tests/test_config_env.py` | 13 | 10 个文档变量逐条验证、双重前缀防护、无前缀写法失效、渠道密钥向后兼容 |

**关键实现约束**：`test_config_env.py` 每条用例都在**独立子进程**里设环境变量后读 `Settings()`，避免主进程状态污染。`test_lifespan.py` 必须用 `with TestClient(app)`——仓库原有 8 处 `TestClient(app)` 都不带 `with`，startup 事件**从未在测试中执行过**，这正是 D-19 长期无人发现的原因。

---

## 3. 缺陷与闸门状态变化

### 3.1 本次关闭 3 项缺陷

| 编号 | 缺陷 | 修复 |
|---|---|---|
| **D-17** | FastAPI `on_event("startup")` 已废弃，测试期每次报 DeprecationWarning | P-3 T-302：迁到 `lifespan` 上下文管理器 |
| **D-19** | 服务启动时自动预跑样本询盘，污染人审队列 | P-3 T-301：改开关控制，默认关闭 |
| **D-20** | 文档化的 11 个 `EVA_*` 变量中 10 个不生效，`EVA_REPOSITORY=postgres` 静默读到 `memory`，违背契约 R-07 | D-20 专项 T-401：`env_prefix="EVA_"` + 3 组 `validation_alias` |

**缺陷总数 20 项**：17 项已关闭（D-01~D-09、D-11~D-14、D-17~D-20），3 项开放（D-10 看板硬编码、D-15 语检依赖体积、D-16 置信度解耦）。

按严重度分布：严重 5 项（D-01~D-05）全修复；高危 6 项（D-06~D-11）5 项修复、D-10 开放；中危 9 项（D-12~D-20）7 项修复、D-15 与 D-16 开放。

### 3.2 新增 2 道闸门

| 闸门 | 事项 | 状态 |
|---|---|---|
| **G-13** | 启动期净化：`on_event` 迁到 lifespan；预跑样本改显式开关、默认关闭 | 通过 |
| **G-14** | 环境变量按文档口径生效：所有 `EVA_*` 变量被 `Settings` 正确读取 | 通过 |

**闸门总数 14 道**（G-1~G-14），全部通过。

### 3.3 用例数演进

`170（v2.0.2）→ 218（v2.1.0）→ 227（v2.2.0）→ 232（P-3）→ 245（+D-20）`

累计 +75 条（+44.1%）。本次新增 18 条 = P-3 的 5 条 lifespan + D-20 的 13 条环境变量绑定，**全部为正向用例、0 条 xfail**。

---

## 4. 文档改动

### 4.1 `docs/TEST_REPORT.md`（+85 / −21 行）

| 改动 | 内容 |
|---|---|
| 报告编号 | `TR-EVA-V2.2.0-20261204` → `TR-EVA-V2.3.0-20261207` |
| 被测版本 | tag `v2.2.0` 基线 + P-3 增量包 + D-20 专项（尚未单独打 tag） |
| 用例数 | 227 → **245**，合计行同步 |
| 新增 §4.8 | 启动期行为（P-3）：5 条用例、`with TestClient` 用法说明、实测输出、环境变量名两次口径修正表 |
| 新增 §4.9 | 环境变量绑定（D-20）：13 条用例分组、修复方案、首次回归 15×401 根因 |
| §6.2 高危段标题 | 「6 项，全部已修复」→「6 项，5 项已修复，1 项开放」（D-10 看板硬编码仍开放，原标题与表内状态矛盾） |
| §6.3 缺陷表 | 标题「9 项，4 项本轮已修复，5 项仍开放」→「9 项，7 项已修复，2 项开放」；D-17 / D-19 改已修复，新增 D-20 |
| §7.2 闸门表 | 新增 G-13、G-14；验收结论改为 15 项缺陷关闭 |
| §7.3 工程债表 | P-3 划线标记本版完成，其余顺延为 P-4~P-6；编号口径说明重写 |

### 4.2 `docs/实施计划.md`（+189 行）

| 章节 | 内容 |
|---|---|
| **§9.4 P-3 增量包** | 插入位置声明、包内依赖图、任务表 T-301~T-303、包依赖校验表、回溯修改登记表、验收口径、已确认决策、§9.4.8 实现过程记录 |
| **§9.5 D-20 专项** | 同结构，任务表 T-401~T-403，§9.5.8 实现过程记录 |

**编号消歧**：§9.5 最初误用「P-4」编号，与工程债表的「P-4 轻量语检」撞号。已按决策改为 **D-20 专项**（按关闭的缺陷编号命名），不占用工程债编号。同步修正三处误写：工程债表 **P-5 = 置信度解耦（D-16）**，不是 P-4。

### 4.3 8 语言 README（各 +6 / −6 行）

覆盖 `README.md` / `zh-CN` / `zh-TW` / `fr` / `es` / `pt-BR` / `ar` / `de`：

| 位置 | 改动 |
|---|---|
| 目录树（第 274 行） | TEST_REPORT 描述用例数 232 → **245** |
| §12 文档地图（第 422 行） | 用例数 232 → **245**；缺陷数 19 → **20** |
| §13.3 已知限制第 6 条（第 457 行） | 用例数 232 → **245**；工程债表述修正；补 G-13 / G-14 说明 |

**额外修复的内在矛盾**：8 种语言都残留「三项工程债（……以及三项较小的）」= 2+3=5 的算术矛盾。已按权威口径改为准确三项——看板指标硬编码（P-6 / D-10）、241 MB 语言检测依赖（P-4 / D-15）、置信度常量与白名单阈值解耦（P-5 / D-16）。同时修掉英文 `The v2.3.0 work added`（口径与其他语言的 P-3 不一致）、阿语夹杂英文词 `transferred`、西语 `cinco deudas técnicas` 残留。

---

## 5. 实施过程中的关键发现

### 5.1 加全局前缀会翻转其他变量的正确写法

P-3 落地时 `Settings` 无 `env_prefix`，实测无前缀的 `PRELOAD_SAMPLES=true` 生效，文档据此改写。D-20 加 `env_prefix="EVA_"` 后情况**反转**——正确写法变回 `EVA_PRELOAD_SAMPLES`：

| 写法 | P-3 时（无 prefix） | D-20 后（有 prefix，当前） |
|---|---|---|
| `PRELOAD_SAMPLES=true` | 生效，预跑 3 条 | **失效**，读到 `false` |
| `EVA_PRELOAD_SAMPLES=true` | 失效，读到 `false` | **生效**，预跑 3 条 |

已回头把 §9.4、§9.5.8、`TEST_REPORT.md` §4.8 与 `apps/api/main.py` 注释里的口径统一改回 `EVA_PRELOAD_SAMPLES`。**改一个配置会翻转其他变量的正确写法，必须回头核对所有已记录的变量名。**

### 5.2 首次全量回归挂 15 条 401——失败表现离根因很远

加 prefix 后漏给渠道密钥两个字段加 alias，`ALIBABA_WEBHOOK_SECRET` 读不到 → 签名密钥变空 → 所有 webhook 请求 401。失败表现（401 鉴权失败）离根因（配置读取）很远，这是这类缺陷难查的原因。补 alias 后恢复，并加用例锁住。

### 5.3 D-20 是 P-3 实施中顺带暴露的更大既有缺陷

文档写的 11 个 `EVA_*` 变量中 **10 个完全无效**——只有 `EVA_API_TOKENS` 因字段名恰好是 `eva_api_tokens` 而碰巧生效。`EVA_REPOSITORY=postgres` 实际读到 `memory`，**按文档配置生产会静默跑在内存模式**，直接违背契约 R-07 的 fail-closed 要求。该缺陷非本次引入，优先级高于原本排队的 P-5 置信度解耦。

### 5.4 统计口径核对时发现的报告自身错误

核对缺陷总数时用 `grep -cE "^\| \*\*D-[0-9]+\*\*"` 得到 23，与预期的 20 不符。逐行排查后确认：§6.3.1「P-1 三项缺陷的修复细节」子表里 D-12 / D-13 / D-14 又各出现一次，属**同一缺陷在修复细节表中的重复引用**，不是三项额外缺陷。

顺带查出报告两处标题与表内状态矛盾（已一并修正）：

| 位置 | 原标题 | 问题 | 修正后 |
|---|---|---|---|
| §6.2 | 6 项，全部已修复 | D-10 仍开放，「全部已修复」不成立 | 6 项，5 项已修复，1 项开放 |
| §6.3 | 9 项，4 项本轮已修复，5 项仍开放 | 中危段只有 D-15、D-16 两项开放，5 是把高危段的 D-10 误算进来 | 9 项，7 项已修复，2 项开放 |

**教训**：`grep -c` 统计表格行数会被「同一编号在不同子表重复出现」污染，核对编号总数必须按**唯一编号**去重，不能直接数匹配行。

---

## 6. 当前状态与后续

### 6.1 工作区状态

```
M  README.md 等 8 个语言版本
M  apps/api/main.py
M  docs/TEST_REPORT.md
M  docs/实施计划.md
M  packages/eva_core/config.py
?? tests/test_lifespan.py
?? tests/test_config_env.py
?? docs/CHANGE_NOTES_20261209.md（本文件）
```

分支 `main`，**全部未 commit / 未 push / 未发版**。

### 6.2 提交前需注意

- **往 `main` 必须走 PR**：ruleset id `28757600` 要求 `docs` / `tests` / `coverage` 三闸门全绿才允许合并，`bypass_actors` 为空。
- **squash 合并后本地需重新对齐**：`git fetch origin && git reset --hard origin/main`，不要 `git pull`（远端 squash 后本地会分叉）。
- 本说明属在途改动记录，**不是正式 Release 说明**；发版时应另写 `docs/RELEASE_NOTES_v2.3.0.md`（正文须自包含，清单完整列出而非只给链接）。

### 6.3 仍阻塞上线的事项

| 类别 | 事项 | 状态 |
|---|---|---|
| **A. 业务方输入** | Q-01~Q-08：真实报价四件套、真实询盘样本、渠道凭据等 | **唯一真正阻塞项**，不得由开发代填 |
| **B. 工程债** | P-4 轻量语检（D-15）、P-5 置信度解耦（D-16）、P-6 看板真实数据（D-10） | 可独立推进 |

---

## 7. 复现命令

```bash
cd C:/Users/94765/WorkBuddy/2026-12-02-09-33-07/eva_repo

# 全量单测（实测 245 passed / 0 failed，33.50 s）
./.venv/Scripts/python.exe -m pytest tests/ -q

# 四层测试 + 压测，约 7 min
./.venv/Scripts/python.exe scripts/run_test_suite.py

# 文档门禁 + 依赖声明完整性
./.venv/Scripts/python.exe scripts/check_docs_consistency.py
./.venv/Scripts/python.exe scripts/check_deps_declared.py
```
