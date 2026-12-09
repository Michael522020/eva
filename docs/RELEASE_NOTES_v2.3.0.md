# Eva v2.3.0 — 启动期净化与环境变量前缀修复

**基线**：v2.2.0（`3e5ef81`） · **本次合并**：PR #2（`8e0ec92`）

用例 227 → **245**，0 失败、0 缺口锁定、0 意外通过。缺陷关闭 3 项（D-17、D-19、D-20），新增放行闸门 2 道（G-13、G-14），闸门总数 14 道全绿。

> **仍不放行上线**。阻塞性质已从代码安全性转为业务输入缺失：Q-01~Q-08 需业务方提供真实报价四件套、真实询盘样本与渠道凭据，**不得由开发代填**。另有 P-4~P-6 三项工程债可独立推进。

---

## 一、关闭的缺陷

| 编号 | 缺陷 | 证据 | 修复 | 状态 |
|---|---|---|---|---|
| **D-17** | FastAPI `on_event("startup")` 已废弃，测试期每次报 DeprecationWarning | 测试输出警告 | P-3 T-302：迁到 `lifespan` 上下文管理器 | 已修复 |
| **D-19** | 服务启动时自动预跑样本询盘，会污染人审队列 | 代码审阅（UP-19） | P-3 T-301：改 `EVA_PRELOAD_SAMPLES` 开关，默认关闭 | 已修复 |
| **D-20** | 文档化的 11 个 `EVA_*` 环境变量中 10 个不生效，`EVA_REPOSITORY=postgres` 静默读到 `memory`，违背契约 R-07 | P-3 实施中实测发现 | D-20 专项 T-401：`env_prefix="EVA_"` + 3 组 `validation_alias` | 已修复 |

**缺陷总数 20 项**：17 项已关闭（D-01~D-09、D-11~D-14、D-17~D-20），3 项开放（D-10、D-15、D-16）。

按严重度：严重 5 项全修复；高危 6 项 5 项修复（D-10 开放）；中危 9 项 7 项修复（D-15、D-16 开放）。

---

## 二、新增放行闸门

| 闸门 | 事项 | 对应缺陷 | 验收口径 | 状态 |
|---|---|---|---|---|
| **G-13** | 启动期净化：`on_event` 迁到 lifespan；预跑样本改显式开关、默认关闭 | D-17、D-19 | 测试输出不再出现 `on_event is deprecated`；默认启动后人审队列不增加；worker 在 lifespan 内启停；至少一条用例用 `with TestClient(app)` 真正触发 lifespan | 通过 |
| **G-14** | 环境变量按文档口径生效：所有 `EVA_*` 变量被 `Settings` 正确读取 | D-20 | 10 个文档变量逐个在子进程中实测生效；双重前缀不生效；无前缀写法失效；渠道密钥两个无前缀变量保持兼容 | 通过 |

---

## 三、P-3 增量包：lifespan 迁移与启动净化

### 3.1 改动内容

| 任务 | 内容 |
|---|---|
| T-301 | 预跑样本从「无条件执行」改为显式开关 `EVA_PRELOAD_SAMPLES`，默认 `false` |
| T-302 | `on_event("startup")` / `on_event("shutdown")` 迁到 `lifespan` 上下文管理器 |
| T-303 | 补 5 条启动期行为用例 |

### 3.2 worker 启停语义必须原样保留

worker 在 `yield` **之前**启动、在 `finally` 里 `stop(timeout=5.0)` 关停。不关停的话，进程退出时队列里未处理的件直接消失——那些件渠道已经收到 202，以为处理了。

### 3.3 为什么后置挂载 lifespan

`lifespan` 依赖下方定义的 `_process_queued`，无法前移到 `app = FastAPI()` 之前。因此走 `app.router.lifespan_context = lifespan` 后置挂载，而不是重新构造 app——后者会动到其他已注册的中间件。

### 3.4 为什么新用例必须用 `with TestClient(app)`

仓库原有 8 处 `TestClient(app)` **都不带 `with`**，startup/shutdown 事件从未在测试中执行过。这正是 D-19 长期无人发现的原因：不带 `with` 的用例只能测到请求处理路径，测不到启动路径。

---

## 四、D-20 专项：环境变量前缀修复

### 4.1 缺陷全貌

`Settings` 此前没有配 `env_prefix`，pydantic 按**字段名**匹配环境变量，导致文档里写的 11 个 `EVA_*` 变量中 **10 个完全无效**——只有 `EVA_API_TOKENS` 因字段名恰好是 `eva_api_tokens` 而碰巧生效。

最危险的一条：`EVA_REPOSITORY=postgres` 实际读到 `memory`，**按文档配置生产会静默跑在内存模式**，直接违背契约 R-07 的 fail-closed 要求。

### 4.2 修复方案

`Settings.model_config` 加 `env_prefix="EVA_"`，并给三个「字段名与文档变量名不一致」的字段加 `validation_alias`：

| 字段 | 文档变量名 | 为什么需要 alias |
|---|---|---|
| `repository_backend` | `EVA_REPOSITORY` | 按字段名会变成 `EVA_REPOSITORY_BACKEND` |
| `eva_api_tokens` | `EVA_API_TOKENS` | 字段名自带 `eva_`，加前缀会要求 `EVA_EVA_API_TOKENS`（双重前缀） |
| `alibaba_webhook_secret` / `allow_unsigned_webhooks` | `ALIBABA_WEBHOOK_SECRET` / `ALLOW_UNSIGNED_WEBHOOKS` | 文档口径本就不带 `EVA_`，加前缀会读不到 |

### 4.3 部署注意事项（破坏性变更）

| 变更 | 影响 | 处置 |
|---|---|---|
| **所有 `EVA_*` 变量现在真正生效** | 此前依赖「配了也不生效」隐式默认值的部署，行为会改变 | 逐项核对 `.env` 与部署清单，确认每个变量都是有意设置的 |
| **无前缀写法失效** | `REPOSITORY_BACKEND` / `PRELOAD_SAMPLES` / `QUEUE_MAXSIZE` 等按字段名写的变量不再生效 | 全部改为 `EVA_` 前缀 |
| **`EVA_REPOSITORY=postgres` 现在会真的连库** | 库不可达时**启动即失败**，不静默降级到内存（契约 R-07） | 部署前确认 Postgres 可达并完成迁移 |
| **渠道密钥两个变量保持无前缀** | `ALIBABA_WEBHOOK_SECRET` / `ALLOW_UNSIGNED_WEBHOOKS` 不受影响 | 无需改动 |

---

## 五、实施过程中的两个关键发现

### 5.1 加全局前缀会翻转其他变量的正确写法

P-3 落地时 `Settings` 无 `env_prefix`，实测无前缀的 `PRELOAD_SAMPLES=true` 生效，文档据此改写。D-20 加 `env_prefix="EVA_"` 后情况**反转**——正确写法变回 `EVA_PRELOAD_SAMPLES`：

| 写法 | P-3 时（无 prefix） | D-20 后（有 prefix，当前） |
|---|---|---|
| `PRELOAD_SAMPLES=true` | 生效，预跑 3 条 | **失效**，读到 `false` |
| `EVA_PRELOAD_SAMPLES=true` | 失效，读到 `false` | **生效**，预跑 3 条 |

**改一个配置会翻转其他变量的正确写法，必须回头核对所有已记录的变量名。**

### 5.2 首次全量回归挂 15 条 401——失败表现离根因很远

加 prefix 后漏给渠道密钥两个字段加 alias，`ALIBABA_WEBHOOK_SECRET` 读不到 → 签名密钥变空 → 所有 webhook 请求 401。失败表现（鉴权失败）离根因（配置读取）很远，这是这类缺陷难查的原因。补 alias 后恢复，并加用例锁住。

---

## 六、验证结果

| 项 | 结果 |
|---|---|
| 全量单测 | **245 passed / 0 failed** |
| 文档门禁 `check_docs_consistency.py` | PASS（211 处 § 引用、37 组数字口径、章节唯一性） |
| 依赖声明 `check_deps_declared.py` | PASS（43 个生产 import 全部有声明） |
| CI 三闸门 | `docs` / `tests` / `coverage` 全绿 |

### 用例数演进

`170（v2.0.2）→ 218（v2.1.0）→ 227（v2.2.0）→ 232（P-3）→ 245（+D-20）`

累计 +75 条（+44.1%）。本次新增 18 条 = 5 条 lifespan + 13 条环境变量绑定，**全部为正向用例、0 条 xfail**。

### 新增测试文件

| 文件 | 用例数 | 覆盖 |
|---|---|---|
| `tests/test_lifespan.py` | 5 | 默认不预跑、开关打开才预跑、worker 启停、无废弃警告、lifespan 异常不吞 |
| `tests/test_config_env.py` | 13 | 10 个文档变量逐条验证、双重前缀防护、无前缀写法失效、渠道密钥向后兼容 |

`test_config_env.py` 每条用例都在**独立子进程**里设环境变量后读 `Settings()`，避免主进程状态污染。

---

## 七、仍阻塞上线的事项

### A. 需业务方输入（不可由开发代填）

`docs/PRD.md` §14.2 的 Q-01 ~ Q-08：真实报价四件套、真实询盘样本、渠道凭据等。**这是唯一真正阻塞上线的原因**，本版未推进也无法代为推进。

### B. 可独立推进的工程债

| 序号 | 事项 | 对应缺陷 | 状态 |
|---|---|---|---|
| ~~P-1~~ | ~~图形编译缓存、仓储落库、有界队列与背压~~ | D-12、D-13、D-14 | v2.1.0 完成 |
| ~~P-2~~ | ~~接入 CI，测试全量进流水线~~ | D-18 | v2.2.0 完成 |
| ~~P-3~~ | ~~lifespan 迁移与启动净化~~ | D-17、D-19 | 本版完成 |
| P-4 | 换用轻量语言检测方案，或改为按需加载 | D-15 | 待推进 |
| P-5 | 置信度改为模型输出并与白名单阈值解耦 | D-16 | 待推进 |
| P-6 | 看板指标改为真实数据驱动 | D-10 | 待推进 |

> **编号口径**：增量包号 = 工程债号。P-2 = 持续集成流水线、P-3 = lifespan 迁移与启动净化、P-4 = 轻量语检、P-5 = 置信度解耦、P-6 = 看板。D-20 专项按它关闭的缺陷命名，不占用工程债编号。

---

## 八、完整变更清单

| 文件 | 改动 |
|---|---|
| `apps/api/main.py` | 删两个 `@app.on_event`，新增 `lifespan`；预跑样本改开关控制；`app.router.lifespan_context` 后置挂载 |
| `packages/eva_core/config.py` | `env_prefix="EVA_"`；3 组 `validation_alias`；`eva_api_tokens` 改 `default_factory=dict`；新增 `preload_samples` |
| `tests/test_lifespan.py` | 新增，5 条 |
| `tests/test_config_env.py` | 新增，13 条 |
| `docs/TEST_REPORT.md` | 报告编号 `TR-EVA-V2.3.0-20261207`；245 用例；新增 `TEST_REPORT.md` §4.8 / §4.9、D-20、G-13 / G-14；修正两处分级标题口径 |
| `docs/实施计划.md` | 新增 `实施计划.md` §9.4 P-3 增量包、§9.5 D-20 专项（含实现过程回填） |
| 变更记录 | 新增 `docs/CHANGE_NOTES_20261209.md`，本次同步的完整变更记录（在途改动记录，非正式 Release 说明） |
| `README.md` + 7 个语言版本 | 用例数 232→245、缺陷数 19→20；修正三项工程债表述的算术矛盾；补 G-13 / G-14 |
