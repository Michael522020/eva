# Eva 多语种询盘应答 Agent — V2.2.0 Release Notes

| 项 | 内容 |
|---|---|
| Release | `v2.2.0` |
| Tag | `v2.2.0` —— 指向本文件所在提交（代码与文档同批提交） |
| 上一版本 | `v2.1.0`（`6851d82`）——落地仓储落库、队列背压与图编译缓存 |
| 发布日期 | 2026-12-04 |
| 本次增量包 | **P-2**（`docs/实施计划.md` §9.3）：持续集成流水线 |
| 本次测试报告 | [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)（编号 TR-EVA-V2.2.0-20261204） |
| 测试结论 | **P-2 全部通过**。227 条用例全绿，0 失败，0 缺口锁定，0 意外通过 |
| 用例规模 | 227 条（L1 单元 93 / L2 安全 87 / L3 并发 47），L4 压测 9 场景 |
| 执行结果 | **227 passed / 0 xfailed / 0 xpassed / 0 failed** |
| 缺陷变化 | **关闭 1 项**（D-18）；已关闭累计 14 项，开放 5 项 |
| 上线判定 | **仍不放行上线**——阻塞项只剩 Q-01~Q-08 业务方输入与 P-3~P-6 工程债 |

> **一句话**：v2.1.0 让这套代码"能扛住量"，v2.2.0 让它"改不坏"。从这一版起，每一次提交都必须跑完文档门禁、三层测试与覆盖率三道闸门，任何一项不过就合不进 `main`。
>
> **仍然不能上线**的原因没有变：真实报价四件套、真实询盘样本、渠道凭据这 8 项要业务方给（Q-01~Q-08）。**本版没有替业务方编造任何一个占位值。**

---

## 一、本次发布内容

### 1.1 文件清单

| 类别 | 文件 |
|---|---|
| **流水线（新增）** | `.github/workflows/ci.yml` |
| **防假绿守卫（新增）** | `scripts/ci_guard.py` |
| **依赖声明校验（新增）** | `scripts/check_deps_declared.py` |
| **守卫自测（新增）** | `tests/test_ci_guard.py`（9 条） |
| **测试脚本（改造）** | `scripts/run_test_suite.py`（新增 `--junit-dir`，产出 junit XML） |
| **依赖声明（改造）** | `pyproject.toml`（`psycopg[binary,pool]`、`pgserver` 进 dev 组、显式声明清华索引）、`uv.lock`（69 → 74 包） |
| **文档（同步）** | `docs/TEST_REPORT.md`、`docs/PRD.md`、`docs/实施计划.md`、本文件、8 个语言 README |
| **仓库配置（新增）** | GitHub ruleset「main 必过检查（CI 三闸门）」（id 28757600） |

### 1.2 增量包任务完成情况

| 任务 | 内容 | 状态 |
|---|---|---|
| T-201 | 运行环境与依赖锁定：固定 uv 与 Python 版本；从 `uv.lock` 导出精确版本清单 | **完成** |
| T-202 | 流水线骨架：三个常驻 job（`docs` / `tests` / `coverage`）+ 一个手动/定时 job（`load`） | **完成** |
| T-203 | PostgreSQL 集成测试真跑 + 跳过守卫：16 条集成用例在真实 PG 上执行，跳过即失败 | **完成** |
| T-204 | 报告产出：测试报告与覆盖率报告作为 artifact 归档 | **完成** |
| T-205 | 失败阻断合并：仓库 ruleset 要求三个检查全绿才允许合并 | **完成** |

---

## 二、流水线怎么跑的

### 2.1 四个 job 的分工

| Job | 触发 | 依赖 | 干什么 | 耗时 |
|---|---|---|---|---|
| `docs` | 每次 push / PR | **零依赖**（只用标准库） | 文档交叉一致性门禁，四层校验 | ~6 s |
| `tests` | 每次 push / PR | PostgreSQL 16 服务容器 | L1/L2/L3 三层测试 + 守卫 | ~46 s |
| `coverage` | 每次 push / PR | PostgreSQL 16 服务容器 | 覆盖率产出，供 T-71 判定 85% / 70% 阈值 | ~49 s |
| `load` | **仅手动触发 + 每日定时** | PostgreSQL 16 服务容器 | 九场景压测，看趋势 | ~5 min |

`docs` job 是刻意的**最快守门员**：它不需要装任何依赖，6 秒就能告诉你文档有没有写歪，不会让人等五分钟才发现一个错别字。

`load` **不在常驻流水线里**，原因有两条：一是压测本身要五分钟，塞进每次提交会让 CI 变成日常负担；二是 CI 机器的 CPU 与本机不同，压测数字**不可与 `docs/TEST_REPORT.md` 里的口径直接对比**——本机报告数字是权威口径，CI 压测的用途是看趋势有没有突变。

### 2.2 依赖怎么装的（这里踩了坑）

第一版 CI 直接用了 `uv sync --locked`，**第一轮就红了**：

```
error: The lockfile at uv.lock needs to be updated, but --locked was provided
```

根因是：`uv.lock` 里记录了解析时用的索引 URL。本机走清华镜像，CI 在美国 runner 上只能用官方 PyPI，两者不是同一个索引。`uv sync --locked` 一看索引对不上，就判定锁文件"需要更新"并直接失败——**这是它的 fail-closed 行为在正常工作，但对跨索引场景不适用**。

本机推不出这个问题，因为本机索引和锁文件一致，这段代码路径根本不会被触发。**只有真实环境能推翻单环境推断。**

最终解法是绕开 `uv sync`，分成两步：

```bash
# 第一步：从锁文件导出精确版本清单（纯 package==version，不联网、不重新解析）
uv export --frozen --no-emit-project --no-hashes --format requirements-txt -o requirements-ci.txt

# 第二步：按清单从官方 PyPI 安装
uv pip install --python .venv/bin/python -r requirements-ci.txt --index-url https://pypi.org/simple
uv pip install --python .venv/bin/python -e . --no-deps --index-url https://pypi.org/simple
```

**版本仍然严格来自 `uv.lock`，只是下载源换了。** `--no-hashes` 是刻意选择：锁文件里的 hash 描述的是镜像提供的文件字节，对另一个索引做 hash 钉死会让构建依赖镜像的确切字节。

### 2.3 守卫：把"绿着跳过"变成显式失败

**这是本版最重要的一件事。**

`tests/test_postgres_repository.py` 的 16 条集成用例在没有数据库时会**整体跳过**，而 pytest 对全部 skip 返回**退出码 0**。也就是说：

```
数据库没起来 → 16 条全跳 → 退出码 0 → CI 全绿 → 什么都没测
```

这是 CI 最危险的假绿形态。`scripts/ci_guard.py` 从 junit XML 里读**真实状态**，而不是信退出码：

```
CI 守卫：测试真实性检查
======================================================================
junit 文件数   ：3
用例总数       ：227
  通过         ：227
  跳过         ：0
  失败         ：0
  错误         ：0
PG 集成用例    ：16 条（跳过 0，失败 0）
----------------------------------------------------------------------
[PASS] 全部用例真跑，无跳过、无失败
======================================================================
```

守卫的断言链（任何一条不满足即失败）：

| 条件 | 拦住的是什么 |
|---|---|
| `total == 0` | 测试根本没跑起来 |
| `failed > 0` 或 `errored > 0` | 有用例失败或报错 |
| `skipped > allow_skipped` | 有用例被跳过（当前口径要求全跑） |
| `pg_total < 16` | PostgreSQL 大概率没起来 |
| `pg_skipped > 0` | 集成用例没真跑 |

守卫本身也有 9 条自测（`tests/test_ci_guard.py`），其中 **8 条断言"应该失败"**——覆盖全通过、有跳过、PG 整体跳过、PG 数量不足、failure、error、空目录、目录不存在、XML 损坏。**守卫自己必须先被证明能失败，否则它就是个摆设。**

---

## 三、CI 抓到的真实缺陷

**这一节是本版最有价值的部分。** CI 不是把已有代码跑一遍就完事，它抓到了一个本机掩盖了的生产缺陷。

### 3.1 `psycopg` 缺 `pool` extra（真实生产缺陷）

CI 第二轮红了，15 个 error：

```
ModuleNotFoundError: No module named 'psycopg_pool'
```

根因：`pyproject.toml` 里只声明了 `psycopg[binary]`，**没写 `pool` extra**。但 `psycopg[binary]` **不含** `psycopg-pool`——而 `PostgresRepository` 正是用 `psycopg_pool.ConnectionPool`。

**为什么本机一直没发现**：本机 venv 里恰好装了 `psycopg-pool`（可能是别的依赖顺带带进来的），把问题掩盖了。**按声明装的干净部署环境，一 import 就炸。**

修复：

```toml
# pool extra 是必需的：PostgresRepository 用 psycopg_pool.ConnectionPool。
# 只写 [binary] 时 psycopg-pool 不会被安装，模块导入即 ModuleNotFoundError。
"psycopg[binary,pool]>=3.2",
```

顺带发现 `pgserver`（集成测试用它拉起便携实例）**同样没在依赖声明里**，一并补进 dev 组。锁文件从 69 个包变成 74 个包。

### 3.2 依赖声明完整性检查（防复发的永久防线）

修完上面那个还不够——下次谁再写错 extra 怎么办？`scripts/check_deps_declared.py` 做的事是：**扫生产代码里 import 的所有顶层模块名，逐个核对它在 `pyproject.toml` 里有没有被声明。**

它读的是已安装元数据里的 `Requires-Dist`，能理解 extras 覆盖关系（哪个分布的哪个 extra 会额外装哪些分布），并且用 `importlib.metadata.packages_distributions()` 做 import 名 → 分布名的反向映射。

这条检查**实测验证过能失败**：临时把 `pool` extra 从声明里去掉，它精确报出 `psycopg_pool` 未声明；还原后 PASS。

### 3.3 三个假绿陷阱（写给下一个接手的人）

| 陷阱 | 现象 | 修法 |
|---|---|---|
| `uv sync --locked` 跨索引必失败 | 锁文件记录索引 URL，换索引后被判定"需要更新" | 改用 `uv export --frozen` 导清单 + `uv pip install -r` 换源安装 |
| 全部 skip 退出码为 0 | 数据库没起来 → 全跳 → CI 全绿 | 从 junit XML 读真实状态，`ci_guard.py` 拦截 |
| 声明与实际环境不一致 | 本机 venv 恰好有某包，掩盖了漏声明 | `check_deps_declared.py` 静态核对 + CI 干净环境实跑 |

---

## 四、失败阻断合并（T-205）

### 4.1 ruleset 配置

仓库建了 ruleset「main 必过检查（CI 三闸门）」（id 28757600）：

| 项 | 值 |
|---|---|
| 目标 | `main` 分支（`~DEFAULT_BRANCH`） |
| 强制级别 | `active` |
| 必过检查 | `docs`、`tests`、`coverage` |
| 严格模式 | 关闭（分支不需要先同步 `main` 就能合） |
| 绕过角色 | **无**——任何人（含管理员）都不能跳过 |

**`load` 刻意不在必过列表里**：它只在手动触发和每日定时时跑，在 push/PR 事件里是 `skipped` 状态。如果把它列进去，**所有 PR 都会永远卡在"Required status check 未通过"**，因为这个检查永远不会在 PR 上跑起来。

### 4.2 这意味着什么

**从这一版起，往 `main` 的所有提交都必须经过 PR，并且三个检查全绿才能合并。**

这是有意的。当前代码的下一步依赖业务方给真实数据（Q-01~Q-08），而**CI 绿线是唯一能挡住回归的机制**。人工审阅会漏，跑不动的流水线等于没有流水线。

---

## 五、测试执行结果

### 5.1 四层结果

| 层 | 名称 | 通过 | 已知缺口锁定 | 意外通过 | 失败 | 耗时 |
|---|---|---|---|---|---|---|
| L1 | 单元回归 | 93 | 0 | 0 | 0 | 28.41 s |
| L2 | 安全专项 | 87 | 0 | 0 | 0 | 7.02 s |
| L3 | 并发专项 | 47 | 0 | 0 | 0 | 13.61 s |
| **合计** | | **227** | **0** | **0** | **0** | **49.04 s** |
| L4 | 压力基准 | 9 场景 | — | — | 0 | 190.25 s |

**与 v2.1.0 对比**：218 → **227** 条（+9，+4.1%），0 缺口锁定 / 0 意外通过 / 0 失败保持不变。新增的 9 条全部是 CI 守卫自测，**全部为正向用例，0 条 xfail**。

### 5.2 CI 实跑记录

| 轮次 | 提交 | 结果 | 说明 |
|---|---|---|---|
| 第 1 轮 | `f6f3481` | ✗ docs ✓ / tests ✗ / coverage ✗ | `uv sync --locked` 索引冲突 |
| 第 2 轮 | `1e3680c` | ✗ docs ✓ / tests ✗ / coverage ✗ | **守卫抓到 `psycopg_pool` 缺 extra 的真实缺陷**（error=15） |
| 第 3 轮 | `ca15b48` | ✓ 全绿 | docs 6 s / tests 46 s / coverage 49 s / load skipped |
| 第 4 轮 | `67eff20` | ✓ 全绿 | 升级 action 到 Node 24 运行时，消除弃用警告 |

**第 2 轮那个"红"是最有价值的**：守卫正确地抓住了真实缺陷，等于用实跑证明了守卫生效——这比任何"应该能拦住"的声明都硬。

产物：`docs/evidence/test_suite_v2.2.0.json`、`docs/evidence/bench_v2.2.0.json`；CI 侧每次运行产出 `test-reports` 与 `coverage-report` 两个 artifact（保留 30 天）。

---

## 六、缺陷状态

| 状态 | 编号 | 数量 |
|---|---|---|
| **已修复** | D-01 ~ D-09、D-11、D-12、D-13、D-14、**D-18**（本版） | 14 |
| **开放（工程债）** | D-10、D-15、D-16、D-17、D-19 | 5 |

完整 19 项缺陷清单见 `docs/TEST_REPORT.md` §6。

| 编号 | 缺陷 | 修复 | 证据 |
|---|---|---|---|
| **D-18** | 无 CI 流水线，测试靠人工触发 | GitHub Actions 三常驻 job + 手动压测 job + ruleset 阻断合并 | CI 实跑四轮全绿；守卫实测拦截真实缺陷；227 条用例含 16 条真实 PG 集成用例 |

---

## 七、仍阻塞上线的事项

### 7.1 需业务方输入（Q-01 ~ Q-08，不可代填）

出处：`docs/PRD.md` §14.2。**这 8 项均为需外部提供的真实业务数据、凭据或业务判断，文档中一律留占位并标注，实施阶段不得由 AI 或开发自行编造填充。** 本版未推进、也无法代为推进。

### 7.2 可独立推进的工程债（P-3 ~ P-6）

| 序号 | 事项 | 对应缺陷 |
|---|---|---|
| ~~P-1~~ | ~~图形编译缓存、仓储落库、有界队列与背压~~ | ~~D-12、D-13、D-14~~ **v2.1.0 完成** |
| ~~P-2~~ | ~~接入 CI，测试全量进流水线~~ | ~~D-18~~ **本版完成** |
| P-3 | 换用轻量语言检测方案，或改为按需加载 | D-15 |
| P-4 | 置信度改为模型输出并与白名单阈值解耦 | D-16 |
| P-5 | `on_event` 迁到 lifespan；启动不再预跑样本 | D-17、D-19 |
| P-6 | 看板指标改为真实数据驱动 | D-10 |

> **编号口径变更说明（重要）**：v2.1.0 及更早，§7.2 这张表里的 **P-4** 才是"接入 CI"，**P-2** 是"换用轻量语言检测方案"，与 `docs/实施计划.md` §9 的**增量包编号**是两套体系。本版起两套编号统一——**增量包号 = 工程债号**，P-2 即"持续集成流水线"，其余顺延一位（P-3 轻量语检、P-4 置信度、P-5 lifespan、P-6 看板）。编号撞车是文档级隐患，看到就要当场统一。

---

## 八、部署注意事项（本版有行为变化）

### 8.1 依赖安装方式变了

| 项 | v2.1.0 及更早 | v2.2.0 |
|---|---|---|
| `psycopg` 声明 | `psycopg[binary]` | **`psycopg[binary,pool]`** |
| `pgserver` | 未声明（靠环境碰巧有） | **已声明进 dev 组** |
| 索引 | 依赖调用方传入 | `pyproject.toml` 显式声明清华镜像为默认 |
| 锁文件 | 69 包 | **74 包** |

**升级方必须重新同步依赖**，不能只升代码：

```bash
uv sync
```

> **注意**：如果你的部署环境是按 `pyproject.toml` **声明**装的（而不是照抄别人的 lock 文件），那它在 v2.1.0 及更早版本上其实**装出来的环境是坏的**——缺 `psycopg-pool`，一 import 就炸。CI 抓到的就是这个。重新 `uv sync` 即可修复。

### 8.2 协作方式变了

| 变更 | 影响 | 必做动作 |
|---|---|---|
| **往 `main` 必须走 PR** | 直接 push 会被 ruleset 拦下 | 走 PR 流程，等 `docs` / `tests` / `coverage` 三个检查全绿 |
| **任何人都不能绕过必过检查** | ruleset 的 `bypass_actors` 为空，包括管理员 | 要紧急改动先修好 CI，或临时改 ruleset（不建议） |
| **action 运行时从 Node 20 升到 Node 24** | 自建 runner 需 ≥ 2.327.1 | 用 GitHub 托管 runner 无影响；自建 runner 需升级 |
| **CI 的压测数字不能与本报告对比** | CI 机器与本机 CPU 不同 | 权威口径看 `docs/TEST_REPORT.md`，CI 压测只看趋势 |

### 8.3 环境变量

**本版没有新增环境变量。** v2.1.0 引入的那批（`EVA_REPOSITORY`、`EVA_MAX_CONCURRENT_MESSAGES`、`EVA_QUEUE_MAXSIZE` 等）口径不变，仍按 v2.1.0 的说明配置。

---

## 九、复现方法

```bash
# 1. 装依赖（lingua 体积大，建议用分块并发下载）
uv pip install -e . --index-url https://mirrors.aliyun.com/pypi/simple/

# 2. 跑全部四层测试 + 压力基准（约 4 分钟）
./.venv/Scripts/python.exe scripts/run_test_suite.py

# 3. 只跑压测
./.venv/Scripts/python.exe scripts/bench.py

# 4. 单独看 CI 守卫的判定（先生成 junit XML）
./.venv/Scripts/python.exe scripts/run_test_suite.py --skip-bench --junit-dir reports/local
./.venv/Scripts/python.exe scripts/ci_guard.py --junit-dir reports/local --expect-pg-cases 16

# 5. 依赖声明完整性检查
./.venv/Scripts/python.exe scripts/check_deps_declared.py

# 6. 文档一致性门禁
./.venv/Scripts/python.exe scripts/check_docs_consistency.py

# 7. 产物
#   evals/runs/test_suite_<时间戳>.json   四层测试汇总
#   evals/runs/bench_<时间戳>.json        压测明细
#   docs/evidence/                       本次发布的最终产物快照
```

**在 GitHub 上看 CI**：

```bash
gh run list --limit 5           # 最近几次运行
gh run view <run-id>            # 某个运行的四个 job 状态
gh run watch <run-id>           # 实时跟
gh run view <run-id> --log      # 完整日志
```

**测试环境**：Windows 10.0.26300 / i5-13500H 12C16T / 31.7 GB RAM / CPython 3.12.14 / `fastapi 0.162` / `langgraph 1.2.18` / `pydantic 2.14` / `lingua-language-detector 2.2.0` / **PostgreSQL 16.2（`pgserver` 便携二进制）**；未配置模型密钥，走 `StubLLM`。CI 侧：GitHub 托管 `ubuntu-latest` / CPython 3.11.9 / `uv 0.12.13` / PostgreSQL 16 服务容器。

---

## 十、已知不覆盖项

| 未覆盖项 | 原因 |
|---|---|
| CI 上的压测数字不可与本报告对比 | CI 机器 CPU 与本机不同，只用于看趋势 |
| 多 Python 版本矩阵 | `lingua` 按 Python 版本分裂（<3.12 → 2.1.1，≥3.12 → 2.2.0），3.12 跑的是**另一个语言检测引擎**，矩阵对比会变成"引擎差异"而非"版本差异"，因此只锁 3.11 |
| pgvector 真实向量检索 | PostgreSQL 未装 `pgvector` 扩展；schema 已在 `DO $$ ... EXCEPTION` 中降级放行（当前 schema 无向量列），但**向量检索路径未被执行** |
| Redis 真实幂等 | 无 Redis 实例；`build_dedupe()` 仍降级为进程内存储。数据库级唯一约束已落地（R-05），Redis 只是加速层 |
| 真实模型调用 | 未配置 `LLM_API_KEY`，分类与重排走规则桩；**所有性能数字测的是链路自身开销，不是模型延迟** |
| 真实询盘分布 | 无真实样本（Q-02 未补齐），评测语料仍为 4 条合成样本（UP-06） |
| 多进程 / 多副本部署 | 存储层与队列已具备多副本基础（数据库唯一约束 + 共享队列），但**未做多副本实测** |
| 前端人审台交互 | 仓库无前端代码 |

---

## 十一、文档索引

| 文档 | 什么时候读 |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | 为什么存在、做什么、相比竞品处于什么位置、如何验收 |
| [`docs/实施计划.md`](docs/实施计划.md) | 先做什么、依赖关系、每道闸门怎么过、增量包定义（**`docs/实施计划.md` §9.2** P-1 与 **§9.3** P-2）、上线清单 |
| [`docs/API.md`](docs/API.md) | 对接服务、错误码、权限点、鉴权落地说明、**§7.2 背压语义与配置项** |
| [`docs/CONTRACT.md`](docs/CONTRACT.md) | **写代码之前** —— 依赖规则、不变量、**`CONTRACT.md` §1.4 存储层接口契约**、**`CONTRACT.md` §1.5 队列与背压契约**、测试要求、审核清单 |
| [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | 本次测试的完整报告：环境、方法、用例、压测、缺陷、Gate、复现、持续集成流水线（**`docs/TEST_REPORT.md` §4.7**） |
| [`docs/RELEASE_NOTES_v2.0.2.md`](docs/RELEASE_NOTES_v2.0.2.md) | v2.0.2 发布说明（G-1~G-8 八道闸门） |
| [`docs/RELEASE_NOTES_v2.1.0.md`](docs/RELEASE_NOTES_v2.1.0.md) | v2.1.0 发布说明（落库、背压、图编译缓存） |
| [`docs/RELEASE_NOTES_v2.2.0.md`](docs/RELEASE_NOTES_v2.2.0.md) | 本文件 |
| [`scripts/check_docs_consistency.py`](scripts/check_docs_consistency.py) | 改了文档，想证明它与其他文档仍然一致 |
