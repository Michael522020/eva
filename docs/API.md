# Eva V2.0 — API 契约

| 项目 | 内容 |
|---|---|
| 文档版本 | v1.0 |
| 基线地址 | `http://127.0.0.1:8000` |
| 关联文档 | `PRD.md`、`CONTRACT.md`、`README.md` |

**修订记录**

| 版本 | 日期 | 修订人 | 说明 |
|---|---|---|---|
| v1.0 | 2026-12-02 | 架构 | V2.0 接口契约初稿。基线 10 个接口全部重定义为统一包络 + 权限点 + 限流 |

> **与基线的差异**：基线的 `/webhooks/alibaba` 直接返回模型序列化结果、全部接口无鉴权、无统一错误体。V2.0 全部重建，差异逐条登记在 §9 变更对照。

---

## 1. 通用约定

### 1.1 统一响应包络

所有对外接口返回同一结构。**任何情况下都不得返回裸模型 JSON 或裸数组**。

```json
{
  "code": 0,
  "message": "ok",
  "data": { },
  "request_id": "01HQ8V3K2M9P",
  "timestamp": "2026-12-02T11:00:00+08:00"
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `code` | int | 0 表示成功，非 0 见 §1.2 错误码字典 |
| `message` | string | 人类可读的简短说明，成功时固定为 `ok` |
| `data` | object / null | 业务数据，失败时为 null |
| `request_id` | string | 请求追踪 ID，等于响应头 `X-Request-Id` |
| `timestamp` | string | ISO 8601 带时区 |

**错误响应示例**：

```json
{
  "code": 40001,
  "message": "报价行匹配不唯一",
  "data": { "missing_info": ["price_not_found:EVA-200X"], "sku": "EVA-200X" },
  "request_id": "01HQ8V3K2M9P",
  "timestamp": "2026-12-02T11:00:00+08:00"
}
```

**HTTP 状态与业务码的关系**：HTTP 状态码表达传输层语义（200 / 400 / 401 / 403 / 404 / 409 / 429 / 500），业务 `code` 表达业务语义。两者必须同时给出，前端优先按 HTTP 状态做分支，`code` 用于精确归因。

### 1.2 错误码字典

| code | HTTP | 含义 | 前端动作 |
|---|---|---|---|
| 0 | 200 | 成功 | 正常渲染 |
| 40001 | 400 | 请求体校验失败 | 高亮字段并提示 |
| 40002 | 400 | 渠道签名校验失败 | 拒绝处理并告警 |
| 40003 | 400 | 抽取失败且无法回退 | 转人工并告警 |
| 40004 | 400 | 报价行匹配不唯一 | 写入缺失项并追问 |
| 40005 | 400 | 认证记录缺失或已过期 | 写入缺失项并追问 |
| 40006 | 400 | 提示词版本不存在 | 阻断处理并告警 |
| 40101 | 401 | 未认证 | 跳登录 |
| 40301 | 403 | 权限点缺失 | 提示所需权限 |
| 40302 | 403 | 高危操作需二次确认 | 弹出确认框并要求输入原因 |
| 40401 | 404 | 询盘或草稿不存在 | 刷新列表 |
| 40402 | 404 | 引用记录不存在或已失效 | 显示"源记录已失效" |
| 40901 | 409 | 重复提交，已幂等命中 | 返回既有结果，不重复处理 |
| 40902 | 409 | 状态机非法迁移 | 拒绝并记录审计 |
| 42201 | 422 | 草稿未通过红线校验 | 展示命中规则，人工处理 |
| 42202 | 422 | 模型生成失败且降级不可用 | 转人工并告警 |
| 42901 | 429 | 触发限流 | 按 `Retry-After` 退避 |
| 50001 | 500 | 内部异常 | 展示请求 ID，便于排查 |
| 50002 | 500 | 数据库不可用 | 拒绝而非静默丢单 |
| 50003 | 500 | 模型服务不可用 | 走降级路径 |

### 1.3 权限点表

| 权限点 | 业务员 | 销售主管 | 合规 | 系统管理员 | 只读审计 |
|---|---|---|---|---|---|
| `eva:inbound:write` | — | — | — | 是 | — |
| `eva:review:read` | 是 | 是 | 是 | 是 | — |
| `eva:review:write` | 是 | 是 | — | 是 | — |
| `eva:dashboard:read` | — | 是 | 是 | 是 | — |
| `eva:audit:read` | — | 是 | 是 | 是 | 是 |
| `eva:guard:config` | — | — | 是 | 是 | — |
| `eva:eval:run` | — | — | — | 是 | — |
| `eva:admin:kill` | — | — | 是 | 是 | — |
| `eva:channel:manage` | — | — | — | 是 | — |
| `eva:config:write` | — | — | — | 是 | — |

**只读审计角色禁看草稿正文与客户 PII 原文**，其 `eva:audit:read` 返回的字段集不含 `draft_text` 与 `body_text`，只含规则编号、引用记录 ID、模型名、提示词版本与时间戳。

12 条红线规则的判定结果同样按角色可见：合规与系统管理员可见全部命中类型，业务员仅见与本条询盘相关的命中，销售主管可见全部命中但不涉客户 PII。

#### 1.3.1 鉴权落地说明（v2.0.2 起已实现）

权限点表在 v2.0.2 已由 `packages/eva_core/security/auth.py` 落地，实测行为如下：

| 项 | 规则 |
|---|---|
| 凭据形式 | `Authorization: Bearer <token>`；令牌由环境变量 `EVA_API_TOKENS` 注入，格式为 JSON 对象 `{ "令牌": "角色名" }` |
| 默认策略 | **默认拒绝**——`EVA_API_TOKENS` 未配置或为空时，所有业务接口一律 401，无令牌即无人可通过 |
| 未认证 | HTTP 401，业务码 40101 |
| 越权 | HTTP 403，业务码 40301。**不使用 404 掩盖资源存在性**——资源不存在返回 404，无权限访问已存在资源返回 403 |
| 接入端点例外 | `/webhooks/*` 走**渠道签名校验**而非账号鉴权（见 §2），且签名默认开启（`ALLOW_UNSIGNED_WEBHOOKS=false`），密钥未配置时拒绝服务 |
| 审计留痕 | 每次鉴权失败（401 与 403）都写入访问审计日志，含主体、角色、方法、路径、所需权限点、状态码 |
| 令牌比对 | 使用 `hmac.compare_digest` 常量时间比较，避免时序侧信道 |
| 凭据存放 | 只从环境变量读取，不落库、不写日志、不回显 |

> **角色到接口的落地映射**：`/api/review/queue`、`/api/citations/*` 需 `eva:review:read`；`/api/review/{id}/{action}`、`/api/review/archive-d` 需 `eva:review:write`；`/api/dashboard` 需 `eva:dashboard:read`；`/api/audit/guard-events` 需 `eva:audit:read`；`/api/admin/kill-switch` 需 `eva:admin:kill`。

### 1.4 限流与超时

| 接口域 | 限流 | 超时 |
|---|---|---|
| 接入端点 | 每渠道 600 次/分钟 | 30 秒 |
| 人审台读写 | 每账号 120 次/分钟 | 10 秒 |
| 审计查询 | 每账号 60 次/分钟 | 15 秒 |
| 管理接口 | 每账号 30 次/分钟 | 10 秒 |
| 评测触发 | 每账号 6 次/小时 | 300 秒 |

限流超出返回 HTTP 429 与业务码 42901，响应头带 `Retry-After`（秒）。

### 1.5 策略阈值引用

以下阈值不在本文件定义，唯一真源在 `docs/PRD.md` §26。此处列出是因为接口行为直接依赖它们。

| 阈值 | 值 | 影响 |
|---|---|---|
| 转人审置信度下限 | 0.85 | 低于此值的决策不得进入发送流程 |
| 自动发送白名单置信度下限 | 0.9 | 低于此值即使满足白名单其余条件也不自动发送 |
| 已验证语种集合 | 13 种 | 不在集合内的语种一律转人审，不自动发送 |
| 命中后重生成次数 | 1 | 超过后直接转人审 |
| 发送重试次数 | 3 | 超过后进死信表并通知业务员 |

---

## 2. 接入域

本域覆盖 3 个渠道：阿里国际站、邮件、WhatsApp。三者的验签方式、归一化规则与幂等键各自独立，但处理主链完全共用。

### 2.1 阿里国际站接入

| 项 | 值 |
|---|---|
| 方法与路径 | `POST /api/v1/webhooks/alibaba` |
| 权限 | 签名校验（非账号鉴权） |
| 限流 | 600 次/分钟 |
| 超时 | 30 秒 |

请求头需带 `X-Alibaba-Signature`（HMAC-SHA256，密钥取自 `channel_bindings`）。

```json
{
  "inquiry_id": "SYN-2026-0001",
  "sent_time": "2026-12-02T03:14:00Z",
  "buyer_name": "Müller GmbH",
  "buyer_email": "kontakt@example.de",
  "buyer_company": "Müller GmbH",
  "buyer_country": "DE",
  "content": "Bitte Angebot für EVA-200X, 2000 Stück, Lieferung in 30 Tagen.",
  "product": "EVA-200X",
  "qty": "2000"
}
```

响应（`data` 部分）：

```json
{
  "message_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "thread_id": 1024,
  "duplicate": false,
  "decision": {
    "action": "review",
    "language": "de",
    "tier": "A",
    "confidence": 0.91,
    "draft_text": "Sehr geehrte Damen und Herren, ...",
    "citations": [
      { "source_type": "quote", "source_id": "Q-10231", "quote": "12.80 EUR" },
      { "source_type": "cert", "source_id": "cert:EVA-200X:CE", "quote": "CE CE-8821" }
    ],
    "missing_info": ["port_not_specified"],
    "risk_flags": [],
    "localize_trace": [
      { "step": "term_lock", "detail": "EVA-200X" },
      { "step": "date", "detail": "2026-12-02 -> 02.12.2026" }
    ],
    "prompt_version": "draft.j2@2026-12-02",
    "model_name": "gpt-4o",
    "degraded": false
  }
}
```

**重复投递**：同一 `inquiry_id` 再次推送，返回 HTTP 200 且 `data.duplicate` 为 true，`data.decision` 为 null，不产生新记录、不重复发送。

**响应码不止 200**：正常期返回 200 与决策本体；峰值期或并发闸门已满时返回 202（件已入队，决策稍后异步产出）；队列也满时返回 429 与 `Retry-After`。完整判定顺序与字段口径见 §7.2，**调用方必须同时处理 200 / 202 / 429 三种码**。

### 2.2 邮件接入

| 项 | 值 |
|---|---|
| 方法与路径 | `POST /api/v1/webhooks/email` |
| 权限 | HMAC 签名（密钥按邮箱账号绑定） |
| 限流 | 600 次/分钟 |
| 超时 | 30 秒 |

请求体为归一化后的邮件结构，字段与 §2.1 一致，额外含 `thread_id`（邮件会话线程标识，可为空）。

**投递路径**：生产环境走 IMAP 轮询，轮询器将新邮件归一化后调用同一处理链路；本端点供外部邮件网关回调。

**响应码**：同 §2.1，正常期 200、峰值期 202、队列满 429。

### 2.3 WhatsApp 接入

| 项 | 值 |
|---|---|
| 方法与路径 | `POST /api/v1/webhooks/whatsapp` |
| 权限 | 应用密钥校验（`X-WhatsApp-App-Secret`） |
| 限流 | 600 次/分钟 |
| 超时 | 30 秒 |

请求体额外含 `wa_message_id` 与 `profile`（客户自填资料，可空）。

**响应码**：同 §2.1，正常期 200、峰值期 202、队列满 429。

---

## 3. 人审域

### 3.1 待审队列

| 项 | 值 |
|---|---|
| 方法与路径 | `GET /api/v1/review/queue` |
| 权限 | `eva:review:read` |
| 限流 | 120 次/分钟 |
| 超时 | 10 秒 |

查询参数：`status`（默认 `pending`）、`language`、`tier`、`action`、`page`（默认 1）、`page_size`（默认 20，上限 100）、`sort`（默认 `priority`）。

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "items": [
      {
        "message_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
        "tier": "A",
        "score_reasons": ["正文写明型号", "正文写明数量", "正文写明交期天数"],
        "language": "de",
        "channel": "alibaba",
        "received_at": "2026-12-02T03:14:00Z",
        "local_received_at": "2026-12-02T04:14:00+01:00",
        "draft_text": "Sehr geehrte Damen und Herren, ...",
        "draft_html": null,
        "citations": [
          { "source_type": "quote", "source_id": "Q-10231", "quote": "12.80 EUR" }
        ],
        "missing_info": ["port_not_specified"],
        "risk_flags": [],
        "localize_trace": [ { "step": "term_lock", "detail": "EVA-2006" } ],
        "confidence": 0.91,
        "model_name": "gpt-4o",
        "prompt_version": "draft.j2@2026-12-02",
        "degraded": false,
        "sender": { "name": "Müller GmbH", "company": "Müller GmbH", "country_code": "DE" },
        "body_text": "Bitte Angebot für ..."
      }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20
  },
  "request_id": "01HQ8V3K2M9P",
  "timestamp": "2026-12-02T11:00:00+08:00"
}
```

### 3.2 人审动作

| 项 | 值 |
|---|---|
| 方法与路径 | `POST /api/v1/review/{message_id}/{action}` |
| 权限 | `eva:review:write` |
| 限流 | 120 次/分钟 |
| 超时 | 10 秒 |

`action` 取值：`accept`、`edit`、`regenerate`、`escalate`、`spam`。

请求体：

```json
{
  "reviewer": "zhangsan",
  "draft_final": "Sehr geehrte Damen und Herren, ...",
  "reject_reason": "语气不当"
}
```

`reject_reason` 取值限定为 14 项固定枚举：

`价格报错`、`价格不该报`、`交期不实`、`认证说错`、`语气不当`、`敬语错误`、`漏答客户问题`、`答非所问`、`太长`、`CTA 不清`、`术语翻错`、`单位换算错`、`不该自动回复`、`其他`。

服务端对未在枚举内的理由返回 HTTP 400 与业务码 40001。**不允许自由填写**——自由填写会让打回分布失去统计意义（见 `PRD.md` FR-09.3）。

> **实现口径（v2.0.2 起）**：`reject_reason` 在请求体中为**可选字段**。当 `action` 为 `escalate` 或 `spam` 且调用方未填时，服务端写入缺省值 `其他` 而非返回 400——理由缺失属于业务侧漏填，不应阻断整条反馈的落库（审计链不能因为一个可选字段缺失而断裂）。非枚举值仍然返回 400。

响应 `data`：

```json
{
  "feedback_id": 88123,
  "queued_for_send": false,
  "message_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "diff_lines": 3
}
```

**各动作语义**：

| 动作 | 行为 | 反馈入库 |
|---|---|---|
| `accept` | 原样采纳并进入发送流程 | 是，记录原稿与终稿相同 |
| `edit` | 以 `draft_final` 为准 | 是，含字符级差异 |
| `regenerate` | 触发一次重新生成并返回新草稿待审 | 是，记录重新生成动作 |
| `escalate` | 转人工跟进，不发送 | 是，必填理由 |
| `spam` | 标记垃圾并归档 | 是，必填理由 |

### 3.3 批量归档

| 项 | 值 |
|---|---|
| 方法与路径 | `POST /api/v1/review/archive` |
| 权限 | `eva:review:write` |
| 限流 | 120 次/分钟 |
| 超时 | 10 秒 |

请求体 `{"message_ids": ["..."], "tier": "D"}`，仅归档 D 类且未发送的询盘。响应 `data.archived` 为真实归档条数——**基线的同名接口只统计不归档，本版修正**。

### 3.4 引用下钻

| 项 | 值 |
|---|---|
| 方法与路径 | `GET /api/v1/citations/{source_id}` |
| 权限 | `eva:review:read` |
| 限流 | 60 次/分钟 |
| 超时 | 10 秒 |

`source_id` 支持 `Q-10231`（报价行）、`cert:{sku}:{cert_name}`、`sku:{sku}` 三种形态。

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "kind": "quote",
    "record": {
      "id": "Q-10231",
      "sku": "EVA-200X",
      "account_tier": "B",
      "qty_min": 1000,
      "qty_max": 4999,
      "incoterm": "FOB",
      "currency": "EUR",
      "unit_price": "12.8000",
      "floor_price": "11.5000",
      "valid_until": "2027-03-31",
      "is_expired": false
    }
  },
  "request_id": "01HQ8V3K2M9P",
  "timestamp": "2026-12-02T11:00:00+08:00"
}
```

引用记录不存在或已失效时返回 HTTP 404 与业务码 40402，`data.kind` 为 `null`，**不补造数据**。

---

## 4. 看板与审计域

### 4.1 运营看板

| 项 | 值 |
|---|---|
| 方法与路径 | `GET /api/v1/dashboard` |
| 权限 | `eva:dashboard:read` |
| 限流 | 60 次/分钟 |
| 超时 | 15 秒 |

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "period": "2026-12-01/2026-12-02",
    "metrics": {
      "first_response_p50_seconds": { "value": 96, "target": "< 180", "state": "ok" },
      "queue_depth": { "value": 12, "target": "< 3x daily mean", "state": "ok" },
      "edit_rate": { "value": 0.24, "target": "< 0.30", "state": "ok" },
      "guard_false_pass": { "value": 0, "target": "0", "state": "ok" },
      "guard_false_block": { "value": 0.06, "target": "< 0.08", "state": "ok" },
      "language_error_rate": { "value": 0.004, "target": "< 0.01", "state": "ok" },
      "spam_precision": { "value": 0.97, "target": "> 0.95", "state": "ok" }
    },
    "unavailable_metrics": [],
    "reject_reason_top3": [
      { "reason": "敬语错误", "count": 14 },
      { "reason": "单位换算错", "count": 9 },
      { "reason": "太长", "count": 6 }
    ],
    "notice": "评测类指标为合成集结果，不可作为上线依据"
  },
  "request_id": "01HQ8V3K2M9P",
  "timestamp": "2026-12-02T11:00:00+08:00"
}
```

**指标缺失规则**：某个指标采集失败时，该指标不出现在 `metrics` 中，而是列入 `unavailable_metrics` 数组并附原因。**禁止用 0 代替缺失值**（见 `PRD.md` FR-08.3）。

**当前实现（`GET /api/dashboard`，无包络）与本节 V1.0 目标契约的差异**：

| 项 | V1.0 目标契约（本节） | 当前实现 |
|---|---|---|
| 路径与包络 | `/api/v1/dashboard` + `code`/`message`/`data` | `/api/dashboard`，无包络 |
| 指标容器 | `metrics`，键为英文 snake_case | `targets`，键为中文名 |
| 缺失表达 | 指标不出现在 `metrics`，列入 `unavailable_metrics` | 指标保留，`actual` 为 `null` |
| 竞品口径 | 不含买家回复率 | 已移除（P-6） |

P-6 增量包已让当前实现满足本节的核心语义要求——**target 与实际值分离、缺失不用 0 冒充**。包络与路径对齐属独立工作，不在 P-6 范围。

**`targets` 每项结构（P-6 起）**：

```json
{
  "targets": {
    "首次响应时长P50": { "target": "< 3 分钟", "actual": null },
    "人工修改率": { "target": "< 30%", "actual": 0.24 },
    "Guard误放行": { "target": "0", "actual": null },
    "Guard误拦率": { "target": "< 8%", "actual": null },
    "语言误判率": { "target": "< 1%", "actual": null }
  }
}
```

`actual` 为 `null` 表示**没有数据源**，不是「实测为零」。各项数据源盘点见 `docs/实施计划.md` §9.6.2。

### 4.2 红线命中审计

| 项 | 值 |
|---|---|
| 方法与路径 | `GET /api/v1/audit/guard-events` |
| 权限 | `eva:audit:read` |
| 限流 | 60 次/分钟 |
| 超时 | 15 秒 |

查询参数：`from`、`to`、`flag`、`message_id`、`page`、`page_size`。

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "items": [
      {
        "message_id": "a1b2c3d4e5f60718293a4b5c6d7e8f90",
        "flag": "G2_below_floor",
        "detail": "报价 9.20 EUR 低于底价 11.50 EUR",
        "prompt_version": "draft.j2@2026-12-02",
        "model_name": "gpt-4o",
        "created_at": "2026-12-02T03:14:07Z"
      }
    ],
    "total": 1
  },
  "request_id": "01HQ8V3K2M9P",
  "timestamp": "2026-12-02T11:00:00+08:00"
}
```

只读审计角色调用时，响应中不含 `detail` 中的客户原文片段。

### 4.3 访问与高危操作审计

| 项 | 值 |
|---|---|
| 方法与路径 | `GET /api/v1/audit/access-logs` |
| 权限 | `eva:audit:read` |
| 限流 | 60 次/分钟 |
| 超时 | 15 秒 |

记录对象、动作、资源、时间、结果。高危操作（kill-switch、规则配置、渠道配置）额外记录操作理由。

---

## 5. 管理域

### 5.1 紧急停止开关

| 项 | 值 |
|---|---|
| 方法与路径 | `POST /api/v1/admin/kill-switch` |
| 权限 | `eva:admin:kill` |
| 限流 | 30 次/分钟 |
| 超时 | 10 秒 |

请求体：

```json
{
  "enabled": true,
  "scope": "global",
  "language": null,
  "country": null,
  "sales": null,
  "reason": "发现红线误放行 1 次，暂停自动发送排查"
}
```

`scope` 取值：`global`、`language`、`country`、`sales`。四个维度独立生效。

**高危操作需二次确认**：服务端要求 `reason` 非空，且请求体必须带 `X-Confirm: kill-switch` 头，否则返回 HTTP 403 与业务码 40302。

响应：

```json
{
  "code": 0,
  "message": "ok",
  "data": {
    "global_off": true,
    "languages": [],
    "countries": [],
    "sales": [],
    "effective_at": "2026-12-02T11:05:00+08:00",
    "note": "新询盘将在 30 秒内全部转人审；已在队列中的草稿保持原状态"
  },
  "request_id": "01HQ8V3K2M9P",
  "timestamp": "2026-12-02T11:05:00+08:00"
}
```

### 5.2 开关状态查询

| 项 | 值 |
|---|---|
| 方法与路径 | `GET /api/v1/admin/kill-switch` |
| 权限 | `eva:admin:kill` |
| 限流 | 30 次/分钟 |
| 超时 | 10 秒 |

### 5.3 渠道绑定管理

| 项 | 值 |
|---|---|
| 方法与路径 | `GET /POST /api/v1/admin/channels` |
| 权限 | `eva:channel:manage` |
| 限流 | 30 次/分钟 |
| 超时 | 10 秒 |

凭据只写入密钥引用，**响应中永不回显密钥明文**，只回显前四位与指纹。

### 5.4 评测触发

| 项 | 值 |
|---|---|
| 方法与路径 | `POST /api/v1/admin/evals/run` |
| 权限 | `eva:eval:run` |
| 限流 | 6 次/小时 |
| 超时 | 300 秒 |

请求体 `{"suite": "all", "baseline_id": "2026-12-01T00:00:00Z"}`。

评测集共 60 条，按来源切分为合成段 20 条、反向生成段 20 条、对抗与真实分布段 20 条；真实分布未到位时该段在报告中显式标记为未覆盖。

评测分两级门禁：第一级为 **24 项断言**的确定性检查，必须 100% 通过；第二级由模型按五维打分（语言自然度、文化贴合、要点覆盖、合规性、CTA 有效性），平均不低于 4.0 且任一维度不低于 3.5。

响应 `data`：

```json
{
  "run_id": "2026-12-02T03:20:11Z",
  "corpus": "self_verified",
  "production_ready": false,
  "assertion_passed": 60,
  "assertion_failed": 0,
  "judge_scores": {
    "语言自然度": 4.3, "文化贴合": 4.1, "要点覆盖": 4.4,
    "合规性": 4.6, "CTA有效性": 4.2
  },
  "judge_average": 4.32,
  "notice": "合成集与反向生成集结果不可作为上线依据",
  "compared_to_baseline": { "judge_average_delta": -0.02, "regression": false }
}
```

`production_ready` 恒为 false，直到真实分布层样本到位并通过（见 `PRD.md` FR-11.5）。

---

## 6. SSE 事件契约

仅用于评测长任务的进度推送，不用于询盘处理主链路。

| 事件 | 载荷 | 说明 |
|---|---|---|
| `progress` | `{"run_id": "...", "done": 12, "total": 60}` | 进度 |
| `log` | `{"run_id": "...", "level": "warn", "message": "..."}` | 运行日志 |
| `done` | 完整结果对象 | **终态**，正常结束 |
| `refuse` | `{"reason": "assertion_failed", "failed": ["AC-07"]}` | **终态**，判定不通过 |
| `error` | `{"code": 50001, "message": "..."}` | **终态**，异常 |

**收尾保证**：一次流式连接必须以 `done`、`refuse`、`error` 三者之一结束。客户端在 300 秒内未收到终态事件必须主动断开并按失败处理。

---

## 7. 幂等、限流与背压

### 7.1 幂等

| 场景 | 幂等键 | 实现 |
|---|---|---|
| 接入端点 | `sha256(channel + ":" + channel_msg_id)[:32]` | Redis `SETNX` 快速判定 + 数据库唯一约束兜底 |
| 人审动作 | 不幂等 | 允许对同一条多次操作，每次入一条反馈记录 |
| 管理操作 | 不幂等 | 开关类操作记录每次变更 |

Redis 不可用时**不得放行**：接入端点返回 HTTP 503 与业务码 50002，重复入库风险高于漏接。

### 7.2 背压

接入端点是**混合模式**：正常期同步返回决策；容量不够时转异步队列；队列也满时明确拒绝。

判定顺序是固定的：

1. **峰值判定**——滑动窗口内到达数超过 30 条/分钟，直接转异步队列，不占并发名额；
2. **并发闸门**——拿不到处理许可时（等待上限 5 秒），转异步队列；
3. **有界队列**——队列满（上限 1000）时返回 HTTP 429 与 `Retry-After`。

| 情形 | HTTP | 响应体 | 语义 |
|---|---|---|---|
| 正常期，同步处理完成 | 200 | `data.decision` 为决策本体 | 与 V1.0 完全一致，已有集成方无需改动 |
| 峰值期或闸门已满，已入队 | 202 | `data.accepted = true`、`data.message_id` | **件已收下**，决策稍后异步产出 |
| 队列也满，已拒绝 | 429 | `data.detail`、`data.message_id`，响应头带 `Retry-After` | **件没收下**，渠道需按 `Retry-After` 重投 |

三条硬约束：

- **不静默丢弃**。队列满必须返回 429，绝不能返回 200 然后把件扔掉——丢了就再也回不来了。
- **队列有界**。积压转移到队列而不是无限堆积在内存里，队列满即拒绝并告警（契约 Q-02 / Q-03）。
- **闸门容量 = 模型并发**。默认 8，与 §2.2 并发矩阵一致；两处不一致时排队请求会在模型层二次堆积，背压形同虚设（契约 Q-05）。

#### 7.2.1 背压参数

| 配置项 | 环境变量 | 默认 | 约束 | 作用 |
|---|---|---|---|---|
| 仓储实现 | `EVA_REPOSITORY` | `memory` | `memory` / `postgres` | 选 `postgres` 而数据库不可达时**进程启动失败**，不静默退回内存（契约 R-07） |
| 数据库连接池 | `EVA_DB_POOL_SIZE` | 20 | 1 ~ 100 | 对齐 §2.2「数据库连接 20」 |
| 数据库连接超时 | `EVA_DB_CONNECT_TIMEOUT` | 5 秒 | > 0 | 启动期不可达即失败 |
| 并发闸门容量 | `EVA_MAX_CONCURRENT_MESSAGES` | 8 | 1 ~ 256 | 同时在处理的询盘数上限，**须与模型并发一致** |
| 队列容量 | `EVA_QUEUE_MAXSIZE` | 1000 | 1 ~ 100000 | 队列满即 429 |
| 许可等待上限 | `EVA_QUEUE_WAIT_SECONDS` | 5 秒 | > 0 | 超时即拒绝并转队列 |
| 队列消费者数 | `EVA_QUEUE_WORKERS` | 2 | 1 ~ 32 | 后台消费者并发 |
| 峰值阈值 | `EVA_PEAK_THRESHOLD_PER_MINUTE` | 30 条/分钟 | ≥ 1 | 超阈值转异步 |

#### 7.2.2 背压指标

`GET /api/v1/healthz` 与 `GET /api/v1/dashboard` 均返回 `data.backpressure`：

```json
{
  "peak": { "threshold_per_minute": 30, "arrivals": 12, "deferred": 3, "window_seconds": 60 },
  "queue": { "depth": 4, "maxsize": 1000, "submitted": 9, "rejected": 0, "peak_depth": 7 },
  "gate": { "limit": 8, "in_flight": 2, "acquired": 41, "rejected": 2, "wait_seconds": 5.0 },
  "worker": { "processed": 8, "failed": 0, "count": 2, "alive": 2 }
}
```

**`queue.rejected` 或 `gate.rejected` 非零就必须告警**——那代表有件没进系统，需要渠道重投。

### 7.3 重试

| 场景 | 重试次数 | 退避 |
|---|---|---|
| 模型调用失败 | 2 | 1 秒 / 4 秒 |
| 发送失败 | 3 | 1 秒 / 4 秒 / 16 秒 |
| 数据库瞬时失败 | 3 | 200 毫秒 / 800 毫秒 / 3 秒 |

全部重试耗尽后：模型调用进降级路径；发送进死信表并通知业务员；数据库失败直接失败，**不吞异常**。

---

## 8. 版本与兼容

| 项 | 约定 |
|---|---|
| 路径版本 | 主版本前缀 `/api/v1` |
| 破坏性变更 | 升主版本，旧版本保留至少一个发布周期 |
| 新增字段 | 向前兼容，客户端必须忽略未知字段 |
| 枚举扩展 | 视为新增，客户端遇到未知枚举值需降级展示而非报错 |
| 弃用 | 响应头带 `Deprecation` 与 `Sunset` |
| 包络变更 | 包络字段只增不改；删除字段必须升主版本 |

**基线迁移说明**：基线的 10 个接口路径不带版本前缀且返回裸数据。本版全部改为 `/api/v1` 前缀 + 统一包络，属破坏性变更（`PRD.md` FR-13.2、`CONTRACT.md` §12）。

---

## 9. 与基线的接口变更对照

| 基线接口 | 本版接口 | 变更类型 | 说明 |
|---|---|---|---|
| `GET /healthz` | `GET /api/v1/healthz` | 路径与包络 | 增加版本与依赖状态 |
| `POST /webhooks/alibaba` | `POST /api/v1/webhooks/alibaba` | 路径与包络 | 统一包络；重复投递结构化 |
| 无 | `POST /api/v1/webhooks/email` | 新增 | 邮件渠道接线 |
| 无 | `POST /api/v1/webhooks/whatsapp` | 新增 | 即时通讯渠道接线 |
| `GET /api/review/queue` | `GET /api/v1/review/queue` | 路径与包络 | 增加分页、筛选、排序、当地时间 |
| `GET /api/citations/{id}` | `GET /api/v1/citations/{id}` | 路径与包络 | 失效引用显式区分 |
| `POST /api/review/{id}/{action}` | `POST /api/v1/review/{id}/{action}` | 路径与包络与语义 | 垃圾动作真实生效；理由固定枚举 |
| `POST /api/review/archive-d` | `POST /api/v1/review/archive` | 路径与语义 | 由"只统计"改为"真实归档" |
| `GET /api/dashboard` | `GET /api/v1/dashboard` | 路径与包络与语义 | 指标真实计算；缺失显式标注 |
| `GET /api/audit/guard-events` | `GET /api/v1/audit/guard-events` | 路径与包络 | 增加时间与规则筛选 |
| 无 | `GET /api/v1/audit/access-logs` | 新增 | 访问与高危操作审计 |
| `POST /api/admin/kill-switch` | `POST /api/v1/admin/kill-switch` | 路径与包络与语义 | 新增业务员维度；二次确认；记录理由 |
| `GET /api/admin/kill-switch` | `GET /api/v1/admin/kill-switch` | 路径与包络 | 同上 |
| 无 | `GET/POST /api/v1/admin/channels` | 新增 | 渠道绑定管理 |
| 无 | `POST /api/v1/admin/evals/run` | 新增 | 评测触发与基线对比 |

**合计**：基线 10 个接口 → 本版 15 个接口，其中 6 个语义修正、2 个新增渠道、4 个新增管理类。
