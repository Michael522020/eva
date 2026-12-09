# Eva · 多语言询盘回复智能体

<p align="center">
  <b>语言：</b>
  <a href="./README.md">英语</a> ·
  <a href="./README.zh-CN.md">简体中文</a> ·
  <a href="./README.zh-TW.md">繁体中文</a> ·
  <a href="./README.fr.md">法语</a> ·
  <a href="./README.es.md">西班牙语</a> ·
  <a href="./README.pt-BR.md">葡萄牙语 (BR)</a> ·
  <a href="./README.ar.md">阿拉伯语</a> ·
  <a href="./README.de.md">德语</a>
</p>

> 面向出口型制造商的询盘处理智能体。它全天候接收进来的贸易询盘，用买家自己的语言起草回复，并且**当某个数字或某份证书可能出错时，绝不会自行发送任何内容。**
>
> **仓库状态：** `main` 分支上的代码是 V1.0 骨架。V2.0 升级方案写在 [`docs/PRD.md`](docs/PRD.md) 里，进度跟踪在 [`docs/实施计划.md`](docs/实施计划.md)。今天真正可用的部分请看[当前状态](#13-current-status)。

| | |
|---|---|
| 文档版本 | v1.0 |
| 项目版本 | Eva V2.0（计划升级） |
| 基线提交 | `7277a23` (2026-10-27) |
| 技术栈 | Python 3.11 · FastAPI · LangGraph · Postgres + pgvector · Redis · Next.js |

---

## 1. 这是什么

**用三句话概括**：

1. 它从 Alibaba.com、邮件和 WhatsApp 接收贸易询盘，识别买家的语言，并查找对应的产品、报价（quote）和认证（certification）记录。
2. 它用买家自己的语言写出一份回复草稿，草稿里的每一个金额都能追溯到报价表中的某一行。
3. 在任何内容发出去之前，它会先跑十二道红线（guardrail）规则。**出现报价、新客户，或任意一条红线命中，都必须由人来审核 —— 绝不自动发送。**

### 能力表

| 能力 | 状态 | 说明 |
|---|---|---|
| 多渠道接入 | `main` 上仅有 Alibaba；V2.0 增加邮件和 WhatsApp，共三个渠道 | 验签，幂等（idempotency），会话聚合 |
| 语言识别 | 13 种已验证语言，24 个市场文化档案 | 巴西强制使用 `pt-BR`；葡萄牙语输出中禁止出现西班牙语触发词 |
| 报价可追溯 | 每个金额都必须等于所引用的报价行 | 如果找不到，就把缺口记录下来 —— 绝不估算 |
| 认证核验 | 12 个认证族，已过期的会被排除 | 不实的认证声明会被剥离并升级处理 |
| 红线闸门 | 12 条规则，全部 fail-closed（出错即拦截） | 规则抛出异常即视为命中 |
| 本地化 | 8 个确定性步骤，不调用模型 | 术语，单位，货币，日期，称谓，问候，节假日，长度 |
| 人审控制台 | 一个界面包含决策所需的全部信息 | 键盘驱动，一键接受，无二次确认 |
| 反馈闭环 | 人工修改回流到少样本，权重高于历史样本 | 14 种固定驳回原因，不允许自由文本 |
| 评测闸门 | 60 个用例的测试集，两层闸门 | 合成数据的分数明确不作为上线标准 |
| kill switch | 全局 / 语言 / 国家 / 销售 | 新询盘在 30 秒内转入人审 |

---

## 2. 架构

```mermaid
graph TB
    subgraph CH["接入"]
        AL[Alibaba.com]
        ML[邮件 IMAP]
        WA[WhatsApp]
        AD["渠道适配器<br/>验签 · 规范化"]
    end
    subgraph GOV["接入治理"]
        DEDUP["幂等"]
        SPAM["垃圾信息甄别"]
        SESS["会话聚合"]
    end
    subgraph AGENT["智能体链路 · LangGraph, 11 个节点"]
        direction LR
        N1[规范化] --> N2[意图] --> N3[分层] --> N4[客户] --> N5[检索]
        N5 --> N6[规划] --> N7[生成] --> N8[本地化] --> N9[红线] --> N10[路由] --> N11[持久化]
    end
    subgraph DATA["知识与规则"]
        PG[("Postgres + pgvector<br/>报价 · 证书 · 术语表 · 文化")]
        GL["12 条红线规则"]
        CP["文化档案 · 24 个市场"]
    end
    subgraph OPS["审核与运维"]
        QC[审核队列]
        DASH[仪表盘]
        AUDIT[审计日志]
        KS[Kill switch]
    end
    AL --> AD
    ML --> AD
    WA --> AD
    AD --> DEDUP --> SPAM --> SESS --> AGENT
    N5 <--> PG
    N8 <--> CP
    N9 <--> GL
    N11 --> PG
    N11 --> QC
    QC --> DASH
    N9 --> AUDIT
    KS -. 生效 .-> N10
```

**分层规则**：红线层只做判断，知识层只产出事实，生成层只负责写文案，本地化层只做确定性变换，路由层只做动作选择。完整规则见 [`docs/CONTRACT.md`](docs/CONTRACT.md)。

---

## 3. 核心流程

### 3.1 一条询盘的端到端流程

```mermaid
flowchart TD
    A[询盘到达] --> B{签名有效?}
    B -- 否 --> B1[拒绝并审计]
    B -- 是 --> C{已处理过?}
    C -- 是 --> C1[返回重复标记]
    C -- 否 --> D[规范化]
    D --> E[垃圾信息甄别]
    E --> F{D 级?}
    F -- 是 --> F1[归档并留痕]
    F -- 否 --> G[聚合会话历史]
    G --> H[意图与线索分层]
    H --> I[客户匹配与语言判定]
    I --> J[检索报价, 证书, 条款, 少样本]
    J --> K{恰好一条报价行?}
    K -- 否 --> K1[记录缺口, 不做估算]
    K -- 是 --> L[规划回答要点与最多 2 个问题]
    L --> M[用目标语言生成]
    M --> N[用 8 个步骤本地化]
    N --> O[十二道红线, fail-closed]
    O --> P{命中?}
    P -- 是 --> P1[剥离或拒绝]
    P -- 否 --> Q[路由]
    P1 --> Q
    Q --> R{动作}
    R -- 自动发送 --> S[在客户本地时间窗口内发送]
    R -- 人审 --> T[进入审核队列]
    R -- 升级 --> U[移交合规]
    R -- 拒绝 --> V[归档]
    S --> W[持久化并写入审计]
    T --> W
    U --> W
    V --> W
```

### 3.2 本地化的八个步骤

```mermaid
flowchart LR
    L1[1 术语锁定] --> L2[2 单位] --> L3[3 货币] --> L4[4 日期]
    L4 --> L5[5 称谓] --> L6[6 时段问候] --> L7[7 节假日] --> L8[8 长度]
    L8 --> T["输出 localize_trace<br/>在人审控制台中可见"]
```

每一步都会写入 `localize_trace`，因此审核人可以准确看到某份草稿到底应用了哪些变换。

---

## 4. 关键时序

```mermaid
sequenceDiagram
    participant B as 买家
    participant CH as 渠道
    participant API as API
    participant AG as 智能体
    participant LLM as 模型
    participant GR as 红线
    participant DB as Postgres
    participant R as 销售
    participant UI as 人审控制台

    B->>CH: 询盘 (德语, 型号 + 数量 + 交期)
    CH->>API: Webhook 回调
    API->>API: 校验签名与幂等
    API->>AG: 入队
    AG->>DB: 加载会话上下文
    AG->>AG: 抽取, 分层, 判定语言
    AG->>DB: 检索报价与证书
    AG->>LLM: 用目标语言生成
    LLM-->>AG: 德语草稿
    AG->>AG: 用 8 个步骤本地化
    AG->>GR: 十二道红线
    GR-->>AG: 命中集合
    AG->>AG: 路由 (有报价则强制人审)
    AG->>DB: 持久化决策与红线事件
    AG->>UI: 加入审核队列
    API-->>CH: 封装响应
    R->>UI: 打开队列
    UI-->>R: 原文, 草稿, 引用行, 缺口, 红线, 追踪
    R->>UI: 编辑并接受
    UI->>DB: 写入反馈 (原始, 最终, 差异, 原因)
    DB->>DB: 编辑后的草稿进入少样本, 权重高于历史样本
```

---

## 5. 快速开始

### 5.1 环境要求

Python 3.11 或 3.12，[`uv`](https://docs.astral.sh/uv/)，Node.js 20，Docker。

### 5.2 运行

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

在另一个终端中：

```bash
cd apps/console
npm install
npm run dev
```

打开 `http://127.0.0.1:3000/review`。队列里有三条占位询盘：一封德语邮件、一条英文 Alibaba 询盘，以及一条巴西葡萄牙语的 WhatsApp 消息。

### 5.3 冒烟测试

```bash
# one sample
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json

# push the same Alibaba payload twice; the second returns {"duplicate": true}
uv run python -m eva_core.agent.run --sample docs/inbound_samples/en_alibaba.json

# evaluation gate (V2.0)
uv run python -m eva_evals.run --gate
```

### 5.4 使用真实数据之前

1. 把真实的 `products.csv`、`quotes.csv`、`certifications.csv` 和 `glossary.csv` 放进 `data/seeds/` —— **不要**放进 `_synthetic`。
2. 在 `docs/inbound_samples/` 里准备至少三条脱敏的真实询盘。
3. 确认至少有三名销售参与人审。
4. 按 [`docs/实施计划.md`](docs/实施计划.md) §8 的上线清单逐项落实。

> **占位数据模式**：代码强制关闭自动发送，读取时会打出 `[SYNTHETIC DATA]` 日志，草稿只能进入人审。**绝不要用它来出真实报价。**

---

## 6. 目录结构与数据量

```
eva/
├── apps/
│   ├── api/                  FastAPI: intake, review APIs, admin APIs
│   └── console/              Next.js console: queue / dashboard / audit
├── packages/
│   ├── eva_core/
│   │   ├── contracts/        Pydantic data contracts
│   │   ├── channels/         Channel adapters: alibaba / email / whatsapp / webform
│   │   ├── ingest/           Normalize, dedupe, spam triage
│   │   ├── identity/         Language detection, customer matching, timezones
│   │   ├── knowledge/        Retrieval, rerank, gap marking
│   │   ├── agent/            State machine, nodes, prompts, generation, localize, route
│   │   ├── guard/            Twelve guardrails, one function each
│   │   ├── outbound/         Send, rate limit, time window
│   │   ├── db/               Repository and schema
│   │   ├── seeds/            Corpus loading and validation
│   │   └── config.py         Single source of truth for parameters
│   └── eva_evals/            Evaluation suite and gate
├── data/
│   ├── seeds/                Real four tables (`_synthetic` holds placeholders)
│   ├── compliance/           Sanctions lists
│   └── culture_profiles.yaml Culture profiles for 24 markets
├── docs/
│   ├── inbound_samples/      Desensitized inquiry samples
│   ├── PRD.md                Product requirements and technical design
│   ├── 实施计划.md            Implementation plan
│   ├── API.md                Interface contract
│   ├── CONTRACT.md           Engineering contract
│   ├── TEST_REPORT.md        Test report (scope, 256 cases, CI pipeline, load results, defects, gates)
│   ├── RELEASE_NOTES_v2.0.md Release notes for the V2.0 document set
│   ├── RELEASE_NOTES_v2.0.2.md Release notes for the gate-closing release
│   ├── RELEASE_NOTES_v2.1.0.md Release notes for the storage and backpressure release
│   └── RELEASE_NOTES_v2.2.0.md Release notes for the CI pipeline release
├── .github/workflows/ci.yml GitHub Actions pipeline (docs / tests / coverage / load)
├── scripts/
│   ├── ci_guard.py           Guard against false-green test runs
│   ├── check_deps_declared.py Dependency declaration completeness check
│   ├── bench.py              Load benchmark (nine scenarios)
│   └── run_test_suite.py     Four-layer test runner
└── evals/runs/               Evaluation run records
```

**数据量**：`data/`（语料，持久化在宿主机上），Docker 卷（Postgres 数据，Redis 持久化）。备份目标与恢复流程见 [`docs/PRD.md`](docs/PRD.md) §12。

---

## 7. 配置

唯一权威来源是 [`docs/PRD.md`](docs/PRD.md) §26。你最常改动的是下面这些：

| 参数 | 默认值 | 含义 |
|---|---|---|
| `auto_send_enabled` | false | 自动发送的总开关；占位模式下强制关闭 |
| `auto_send_min_confidence` | 0.85 | 低于该值时，决策交给人工处理 |
| `auto_send_whitelist_confidence` | 0.9 | 自动发送所需的白名单置信度下限 |
| `verified_languages` | 13 种语言 | 允许自动发送的语言 |
| `prompt_version` | draft.j2@2026-12-02 | 提示词版本标记 |
| `synthetic_data` | true | 占位模式；强制关闭自动发送 |
| `im_send_hour_start` / `end` | 8 / 20 | 以客户本地时间计算的即时消息发送窗口 |
| `guard_reject_max_retries` | 1 | 红线命中后重新生成的上限次数 |
| `send_retry_max` | 3 | 发送重试次数 |

### 7.1 服务端口

| 服务 | 端口 |
|---|---|
| API | 8000 |
| 人审控制台 | 3000 |
| 数据库 | 5432 |
| 缓存 | 6379 |

### 7.2 V2.0 目标指标

| 指标 | 目标 |
|---|---|
| 首次响应时间 P50 | 3 分钟以内 |
| 端到端草稿产出 | P95 在 12 秒以内 |
| 草稿生成 | P95 在 8 秒以内 |
| 人工修改率 | 30% 以内 |
| 红线漏放 | 0（硬指标，出现一次即回滚） |
| 红线误拦 | 8% 以内 |
| 语言误判率 | 1% 以内 |
| 垃圾信息识别精确率 | 95% 以上 |

---

## 8. 运维手册

### 8.1 销售

| 我想 | 操作 |
|---|---|
| 查看今天的询盘 | 打开审核队列；A 级排在最前面 |
| 判断草稿能不能用 | 看右侧的三个面板：引用了哪一行报价，缺了什么，哪条规则被触发 |
| 编辑草稿 | 就地编辑；左侧的原文保持不动 |
| 接受并发送 | 按 `A` 或点击按钮 —— **一键即发，没有确认对话框** |
| 标记为垃圾信息 | 按 `X` 并选择一种固定驳回原因 |
| 在询盘之间切换 | `J` 下一条，`K` 上一条 |

### 8.2 销售负责人

| 我想 | 操作 |
|---|---|
| 看全局情况 | 仪表盘；某项指标显示 "data unavailable" 表示采集失败，而不是数值为零 |
| 找出哪条询盘卡住了 | 从任意指标下钻到样本 |
| 提出规则变更 | 提交提案；提案要走审核并提升版本 —— 规则绝不在线上直接改 |

### 8.3 合规

| 我想 | 操作 |
|---|---|
| 查询红线命中 | 审计页，可按时间、规则和询盘筛选 |
| 追溯某一次命中 | 打开即可看到草稿、引用的记录以及被剥离的句子 |
| 查看已经发出去的内容 | 发送日志：时间，收件人，满足了哪些白名单条件，置信度 |
| 停止自动发送 | 按全局、语言、国家或销售维度切换 kill switch |

### 8.4 管理员

| 我想 | 操作 |
|---|---|
| 接入一个渠道 | 渠道绑定；凭据只以引用形式存储，不会被回显 |
| 紧急停止 | kill switch；新询盘在 30 秒内转入人审 |
| 回滚提示词 | 提示词版本表支持回滚到任意历史版本 |
| 运行评测 | 在管理页触发；一旦失败即阻止合并 |

---

## 9. 故障排查

| 症状 | 可能原因 | 处理方式 |
|---|---|---|
| 收不到询盘 | 验签失败，幂等误判，或渠道凭据过期 | 在审计页查看接入侧的拒绝记录；核对渠道绑定 |
| 草稿里没有价格 | 没有匹配到报价行，或匹配到多行 | 查看缺口字段 —— **绝不要手工填价格**；要么补全报价表，要么去问买家 |
| 草稿语言不对 | 语言识别错误 | 查看本地化追踪；如果错误率超过 1%，补充特征词 |
| 草稿总被打回来重改 | 先看排名前三的驳回原因 | 修掉排第一的原因 —— 一条规则或一条语料 —— 而不是去加功能 |
| 所有内容都进了人审 | 白名单过严，或 kill switch 处于开启状态 | 检查开关状态，并确认该语言在 `verified_languages` 中 |
| 仪表盘指标全是零 | 采集失败 | 缺失的指标会被明确标注；显示出来的 0 一定是真实的 0 |
| 发送全部失败 | 凭据过期，发送窗口未开启，或死信积压 | 检查死信表；注意即时消息只在本地时间 08:00 到 20:00 之间发送 |
| 评测突然变红 | 语料导入冲突，或规则变更 | 判断是断言失败还是分数下滑 —— **绝不要为了变绿而修改评测集** |
| 重启后数据消失 | 仍在使用内存仓储 | 设置 `EVA_REPOSITORY=postgres` 让写入落到数据库；检查迁移是否已应用 |

**排查顺序**：先分类（接入 / 生成 / 规则 / 路由 / 存储），再动手。跨层乱猜只会浪费时间。

---

## 10. 安全与权限

- 所有接口默认拒绝；权限按角色授予（见 [`docs/API.md`](docs/API.md) §1.3）。
- 接入接口通过渠道签名鉴权；只读审计角色看不到草稿正文和客户 PII，字段集合在服务端裁剪，而不是靠浏览器隐藏。
- 密钥只从环境变量注入 —— 绝不存储、记录日志或在报错中回显。
- 客户邮箱在日志中部分脱敏；手机号只保留后四位。
- 红线是 fail-closed 的：**任何规则异常都视为命中**，因为偶尔多拦一次比放过一次便宜得多。
- 如果读取不到 kill switch 状态，就按全局关闭处理。少发一条，好过发错一条。

---

## 11. 备份与恢复

| 层级 | 数据 | RTO | RPO | 方法 |
|---|---|---|---|---|
| L1 关键 | 报价，认证，规则版本，提示词版本 | 30 分钟 | 15 分钟 | 基础备份 + WAL 归档 |
| L2 重要 | 询盘，草稿，红线事件，发送日志 | 2 小时 | 1 小时 | 每日全量备份 + WAL |
| L3 一般 | 反馈，少样本池，评测记录 | 8 小时 | 24 小时 | 每日全量备份 |

> **不要把数据库目录直接复制当作备份。** WAL 和共享缓冲区状态会不一致，恢复出来的数据会被悄悄损坏。请使用数据库自带的备份工具，并在每次恢复后核对行数和引用一致性。

---

## 12. 文档索引

| 文档 | 什么时候读 |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | 你想了解它为什么存在，做什么，相比竞品处于什么位置，以及如何验收 |
| [`docs/实施计划.md`](docs/实施计划.md) | 你想了解先做什么，依赖关系，每道闸门怎么过，以及上线清单 |
| [`docs/API.md`](docs/API.md) | 你要对接服务，或需要错误码和权限点 |
| [`docs/CONTRACT.md`](docs/CONTRACT.md) | **写代码之前** —— 依赖规则、不变量、测试要求、审核清单 |
| [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | 你想看完整测试报告：范围、方法、256 条用例、压测结果、20 项缺陷与放行 Gate |
| [`docs/RELEASE_NOTES_v2.0.2.md`](docs/RELEASE_NOTES_v2.0.2.md) | 你想看关掉八道闸门那版的发布说明：改了什么、怎么部署、还剩什么阻塞上线 |
| [`docs/RELEASE_NOTES_v2.1.0.md`](docs/RELEASE_NOTES_v2.1.0.md) | 你想看加入落库、背压与图编译缓存那一版的说明：改了什么、怎么部署、202/429 响应语义 |
| [`docs/RELEASE_NOTES_v2.2.0.md`](docs/RELEASE_NOTES_v2.2.0.md) | 你想看接入持续集成流水线那一版的说明：改了什么、防假绿守卫怎么拦、CI 抓到的真实依赖缺陷、分支保护怎么配 |
| [`scripts/check_docs_consistency.py`](scripts/check_docs_consistency.py) | 你改了文档，想证明它与其他文档仍然一致 |

---

## 13. 当前状态

### 13.1 升级范围

V2.0 在基线之上覆盖 **24 项升级**，分为四类：5 项阻断项、8 项能力项、8 项工程质量项和 3 项能力扩展项。每一项都有负责人和所属阶段。带证据的完整清单见 [`docs/PRD.md`](docs/PRD.md) §5.1。

### 13.2 功能完成度

| 模块 | 状态 | 说明 |
|---|---|---|
| 渠道接入 | 部分完成 | Alibaba 已接通；邮件和 WhatsApp 落在 M2 阶段 |
| 抽取与检索 | 部分完成 | 模型抽取是硬编码的；账户分层与线索分层仍然混在一起 |
| 生成 | 骨架 | 目前是硬编码模板；V2.0 会接入目标语言模型 |
| 红线 | 基本可用 | 十二条规则已实现且 fail-closed；认证剥离的覆盖范围还需扩大 |
| 本地化 | 部分完成 | 八步框架已存在；术语翻译和按时段问候尚未生效 |
| 存储 | 双后端 | `EVA_REPOSITORY` 选内存或 Postgres；v2.1.0 已把 Postgres 通路端到端接通 |
| 人审控制台 | 可用 | 队列和仪表盘已能运行；指标仍需改成真实计算 |
| 评测 | 骨架 | 当前的闸门用常量打分；V2.0 会把它重建成三层的测试集 |
| 权限控制 | 无 | V2.0 会引入五角色权限模型 |

### 13.3 已知限制

1. **占位数据**：随包提供的每一行都是虚构的。价格、证书编号和证书 ID 仅供示意，绝不可用于真实报价。
2. **自动发送默认关闭**：这是设计决策，不是缺陷。
3. **评测分数不是上线标准**：合成数据集和反向生成的数据集相对真实分布跑出来的结果偏乐观。报告首页会带上这条提醒。
4. **多轮上下文只覆盖单个会话**：跨会话的客户历史尚未聚合。
5. **只读审计角色看不到草稿正文**：这是有意为之的访问控制，不是缺陷。
6. **代码闸门已关，但仍不是生产服务**：v2.0.2 修复了全部八道上线闸门（G-1~G-8）——业务接口全部接入鉴权、Webhook 签名默认开启、两处并发竞态已闭合、注入模式表扩到覆盖十种语言的 33 条规则。v2.1.0 又补上三道规模化闸门（G-9~G-11）：编译好的图被缓存复用而不是每条消息重编一次，存储可落库到 Postgres，慢消费者撞上有界队列而不是无限增长。v2.2.0 再补上持续集成这道闸门（G-12）：每次提交都要跑三道检查——文档门禁、对着真实 PostgreSQL 的三层测试、覆盖率——并且分支规则挡住没跑绿的合并。测试全绿：256 条用例、0 失败、0 缺口锁定。真正阻塞上线的已经不是代码安全性，而是缺失的输入：八项决策仍需真实业务数据与凭据（见 §14），另有一项工程债待清（241 MB 的语言检测依赖）。本版的 P-3 增量包又补上启动净化闸门（G-13）：`on_event` 迁到 `lifespan`，预跑样本改为默认关闭。D-20 专项修复让文档化的 `EVA_*` 环境变量全部生效（G-14）。P-6 增量包又补上看板指标闸门（G-15）：每项指标都给出目标值与实测值，无数据源的指标显式返回 null 而非硬编码字符串。P-5 增量包又补上置信度解耦闸门（G-16）：路由产出的置信度不再等于白名单阈值，该项检查才真正具备筛选能力。完整报告见 [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)；请把这份代码当作已加固的骨架，而非生产服务。

### 13.4 不在范围内

线索获取，主动触达，自动化跟进序列，独立站点与多语言 URL，报价审批流，合同与付款，货币换算，提示词自动优化。

---

## 14. 待决事项

仍有八项决策需要本仓库之外的输入。每一项都卡住一个特定阶段，而且**任何人 —— 无论是人还是模型 —— 都不许编造这些值**。

| 编号 | 事项 | 需求来源 | 卡住的部分 |
|---|---|---|---|
| Q-01 | 真实且脱敏的报价、认证、产品和术语表 | 业务方 | M0 数据迁移和全部评测 |
| Q-02 | 覆盖三种语言的至少三条脱敏真实询盘 | 业务方 | 评测测试集中的真实分布部分 |
| Q-03 | 至少三名销售的书面确认 | 销售负责人 | 阶段 1 推广 |
| Q-04 | 渠道凭据（Alibaba app key、邮箱 IMAP、WhatsApp app secret） | IT | M2 渠道接入 |
| Q-05 | 模型服务选型和月度预算上限 | 决策负责人 | 技术选型和资源预算 |
| Q-06 | 告警渠道（企业微信或钉钉 webhook） | IT | FR-08 告警 |
| Q-07 | 证书编号格式和校验位规则 | 合规 | FR-03.7 剥离逻辑 |
| Q-08 | 24 个市场文化档案中标记为未验证的字段 | 业务方 | M3 语言启用 |

---

## 15. 贡献与校验

```bash
uv sync
uv run pytest -q                              # unit and contract tests
python -m pytest tests/test_postgres_repository.py -v   # real PostgreSQL integration
python scripts/run_test_suite.py             # four layers + load benchmark (about 4 min)
python scripts/bench.py                       # load benchmark only
python scripts/check_docs_consistency.py --root .   # documentation consistency

# --- CI pipeline (local equivalents of the four GitHub Actions jobs) ---
python scripts/run_test_suite.py --skip-bench --junit-dir reports/local   # L1/L2/L3 + junit XML
python scripts/ci_guard.py --junit-dir reports/local --expect-pg-cases 16  # fail on skipped or failed cases
python scripts/check_deps_declared.py                                      # import vs. pyproject declarations
gh run list --limit 5                                                      # recent CI runs
gh run view <run-id> --log                                                 # full CI log
```

文档校验器跑四层检查：引用是否存在，语义是否对齐，数值是否一致，以及章节编号是否唯一。它也是本仓库文档集自身使用的同一道闸门。

---

## 16. 语言

本 README 是英文母版。翻译版本放在同级文件中，并通过同一道一致性闸门保持同步。

<p align="center">
  <a href="./README.md">英语</a> ·
  <a href="./README.zh-CN.md">简体中文</a> ·
  <a href="./README.zh-TW.md">繁体中文</a> ·
  <a href="./README.fr.md">法语</a> ·
  <a href="./README.es.md">西班牙语</a> ·
  <a href="./README.pt-BR.md">葡萄牙语 (BR)</a> ·
  <a href="./README.ar.md">阿拉伯语</a> ·
  <a href="./README.de.md">德语</a>
</p>

---

## 许可证

本仓库的代码和文档采用 MIT 许可证。随包提供的占位数据是合成的，不含任何真实商业价值。
