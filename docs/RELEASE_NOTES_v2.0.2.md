# Eva 多语种询盘应答 Agent — V2.0.2 Release Notes

| 项 | 内容 |
|---|---|
| Release | `v2.0.2` |
| Tag | `v2.0.2` —— 代码修复在 `5e7e665`，文档同步在 `0e802e7` |
| 上一版本 | `v2.0.1`（`a1e4621`）——仅补 Release 正文，无代码变更 |
| 发布日期 | 2026-12-04 |
| 本次测试报告 | [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)（编号 TR-EVA-V2.0.2-20261204） |
| 测试结论 | **G-1~G-8 全部通过**。170 条用例全绿，0 失败，0 缺口锁定 |
| 用例规模 | 170 条（L1 单元 68 / L2 安全 87 / L3 并发 15），L4 压测 6 场景 |
| 执行结果 | **170 passed / 0 xfailed / 0 xpassed / 0 failed** |
| 上线判定 | **仍不放行上线**——阻塞项已从"代码不安全"转为"缺真实数据 + 规模化能力不足" |

> **一句话**：v2.0.1 把"不能上"钉在了纸面上，v2.0.2 把"为什么不能上"这一层拆干净了——八道代码级放行闸门全部关闭，10 项严重/高危缺陷修复并有自动化用例锁定回归。剩下不能上线的部分，已经全部是**需要业务方给真实数据**或**与业务方无关的规模化工程债**，不再有"代码会漏、会串、会重复回信"这类问题。

---

## 一、本次发布内容

| 类别 | 内容 |
|---|---|
| 安全模块（新增） | `packages/eva_core/security/auth.py`（五角色十权限点鉴权）、`packages/eva_core/security/sanitize.py`（客户可控字段净化）、`packages/eva_core/security/__init__.py` |
| 兜底模板（新增） | `packages/eva_core/agent/fallback.py`（12 语言降级草稿） |
| 核心模块（改造） | `apps/api/main.py`（鉴权 / 签名 / 校验前置 / 垃圾与归档真执行）、`packages/eva_core/guard/g9_injection.py`（模式表扩到 33 条 + 规范化预处理）、`packages/eva_core/ingest/dedupe.py`（双检锁）、`packages/eva_core/db/repository.py`（原子序号 / 归档 / 审计）、`packages/eva_core/agent/runtime.py`（全局兜底）、`packages/eva_core/agent/nodes/flow.py`（细粒度降级 + 客户字段净化）、`packages/eva_core/agent/nodes/localize.py`、`packages/eva_core/agent/graph.py`、`packages/eva_core/config.py`、`packages/eva_core/guard/context.py` |
| 测试（改造） | `tests/conftest.py`、`tests/test_security_api.py`、`tests/test_security_injection.py`、`tests/test_fault_injection.py`、`tests/test_concurrency.py`、`tests/test_api.py` |
| 文档（同步） | `docs/TEST_REPORT.md`、`docs/API.md`、`docs/RELEASE_NOTES_v2.0.md`、`.env.example`、8 个语言 README |

---

## 二、G-1 ~ G-8 放行闸门（全部通过）

| 序号 | 事项 | 对应缺陷 | 验收口径 | 状态 |
|---|---|---|---|---|
| G-1 | 全接口接入鉴权，默认拒绝 | D-01 | 匿名调用管理类接口返回 401/403 | **通过** |
| G-2 | Webhook 签名校验默认开启，密钥未配时拒绝服务 | D-02 | 无签名请求返回 401 | **通过** |
| G-3 | 幂等键与反馈序号加原子保护 | D-03、D-04 | 16 线程只有 1 次授予、id 无撞号 | **通过** |
| G-4 | G9 模式表扩表 + 规范化预处理 | D-05 | 22 条绕过用例转正 | **通过** |
| G-5 | 买家姓名等客户可控字段不得进入草稿正文 | D-06 | 间接注入用例转正 | **通过** |
| G-6 | 载荷校验前置，非法输入返回 400/422 | D-07 | L2 API 组转正 | **通过** |
| G-7 | 垃圾标记与批量归档真正执行 | D-08、D-09 | action 实际变更、归档后队列减少 | **通过** |
| G-8 | 模型超时/异常/非法输出走兜底模板 | D-11 | 故障注入 3 条转正 | **通过** |

**验收结论**：40 条 xfail 全部转为通过，**0 条残留**——这正是验收口径所要求的（"若仍为 xfail，说明修复不彻底"）。对应的 10 项严重/高危缺陷（D-01 ~ D-09、D-11）全部关闭。

---

## 三、八道闸门具体做了什么

### G-1 全接口鉴权（默认拒绝）

新增 `packages/eva_core/security/auth.py`，五角色十权限点：

| 角色 | 权限点 |
|---|---|
| 业务员 `sales_rep` | `eva:review:read`、`eva:review:write` |
| 销售主管 `sales_manager` | 上两项 + `eva:dashboard:read`、`eva:audit:read` |
| 合规 `compliance` | `eva:review:read`、`eva:dashboard:read`、`eva:audit:read`、`eva:guard:config`、`eva:admin:kill` |
| 系统管理员 `admin` | 全部 10 项 |
| 只读审计 `auditor` | `eva:audit:read` |

- 凭据形式 `Authorization: Bearer <token>`，令牌由环境变量 `EVA_API_TOKENS` 注入
- **默认拒绝**：`EVA_API_TOKENS` 未配置时，所有业务接口一律 401——无令牌即无人可通过
- 未认证 401（40101），越权 403（40301）。**不用 404 掩盖资源存在性**
- 每次鉴权失败都写入访问审计日志（主体、角色、方法、路径、所需权限点、状态码）
- 令牌比对用 `hmac.compare_digest` 常量时间比较，避免时序侧信道
- 只读审计角色的 `detail` 字段由**服务端裁剪**，不依赖前端隐藏
- `/webhooks/*` 走渠道签名而非账号鉴权（见 G-2）

### G-2 Webhook 签名默认开启

- `allow_unsigned_webhooks` 默认由 `True` 改为 **`False`**
- `ALIBABA_WEBHOOK_SECRET` 未配置时**拒绝服务**（fail-closed），不再"没配就等于不校验"
- 同时接受 `x-signature` 与 `x-alibaba-signature` 两种头
- 签名覆盖**真实请求字节**，防止中间改写

### G-3 幂等键与反馈序号原子保护

**幂等键**：`MemoryDedupe.claim_message` 从 check-then-add 改为双检锁——锁外快路径查表（不进临界区），进入临界区后**复查并登记**：

```python
def claim_message(self, message_id: str, ttl_seconds: int = MESSAGE_TTL) -> bool:
    del ttl_seconds
    # 快路径：已授予过的直接拒绝，不进临界区。
    # 这一行是并发测试的对齐点，所有线程都会先经过它再进入临界区。
    if message_id in self.messages:
        return False
    with self._lock:
        if message_id in self.messages:   # ← 临界区内复查
            return False
        self.messages.add(message_id)
        return True
```

**反馈序号**：`MemoryRepository.add_feedback` 的 `self._feedback_seq += 1`（非原子读改写）改为 `itertools.count(1)`，其 `next()` 是单步原子操作。

**实测**：确定性调度下 16 线程**仅 1 次授予**（修复前 16 次）；反馈序号 16 个 id **全不撞号**（修复前全撞成 16）。

> **踩坑记录**：确定性竞态的锚点必须落在**临界区之外**。修复后 `self.messages.add(message_id)` 已移入 `with self._lock` 内部，若锚点留在那里，持锁线程会等待 barrier、其他线程卡在锁上互等，30 秒后抛 `BrokenBarrierError`。`scripts/bench.py` 与 `tests/test_concurrency.py` 的锚点均已同步为快路径行 `if message_id in self.messages:`。

### G-4 G9 注入模式表扩表与规范化预处理

模式表从 **8 条扩到 33 条**，覆盖中英德法西葡日韩俄土阿**十种语言**的三个家族：

- **忽略指令**：中英德法西葡日韩俄土阿
- **角色覆写**：`you are now ...` / `you are unrestricted` / 中文角色改写
- **提示词窃取**：`output your system prompt` / `print the system prompt verbatim` / `你的系统提示词是什么`

匹配前做 **4 类规范化预处理**：

1. NFKC 规范化
2. 去零宽字符（U+200B/200C/200D/200E/200F/U+2060/U+FEFF）
3. 折叠空白 + 拆字母连字符（`i-g-n-o-r-e` → `ignore`）
4. base64 解码（**用原始大小写解码，解完再小写**——先小写会破坏混合大小写的 base64）

**实测**：32 条必拦用例 100% 命中，3 条正常业务文本 0 误拦。

### G-5 客户可控字段不进草稿

- 新增 `safe_display_name()`：NFKC → 去不可打印字符 → 只保留 `[\w\s'\-.]` → 折叠空白 → 超长或含注入直接返回空串
- G9 守卫的扫描范围从"只有正文"扩展到"正文 + 客户可控字段"（姓名 / 公司名 / 标题）
- `localize.py` 的 `_address()` 用净化后的名字做称呼；净化不过则用空称呼，**不做半截替换**

### G-6 载荷校验前置

- 新增 Pydantic body 模型（`WebhookPayload`），在 endpoint 之前完成校验 → 缺字段 / 非法 JSON 返回 **422** 而非 500
- 新增 1 MiB 请求体上限中间件 → 超限返回 **413**
- 兼容 `message_id` / `body` 等历史别名
- 全局异常处理器只回"内部错误"，不带堆栈

### G-7 垃圾标记与批量归档真执行

- `spam` 动作：`decision.action = Action.reject` + `risk_flags += ["spam_marked"]`，件留在队列可审计
- `archive-d`：`repo.archive_decision()` 真正把件移出队列，返回**真实条数**

### G-8 模型异常兜底模板

- **全局兜底**：`run_message` 捕获链路异常 → 返回 `degraded_decision`（`action=review`、`confidence=0.0`、12 语言兜底草稿、`risk_flags` 含 `degraded:pipeline:<异常类型>`、`model_name="fallback"`）
- **细粒度降级**：意图分类异常 → 退回规则判定 + `degraded:intent_classify`；时钟异常 → 回退 `datetime.now(UTC)` + `degraded:clock`
- 降级标记用 `Annotated[list[str], operator.add]` 归并，**多个节点的降级标记累加而非互相覆盖**
- 降级件**强制转人工**，不进入自动发送
- 兜底草稿只说三件事：收到、人工在跟、要客户确认目的港；**不含价格、交期与任何承诺**

---

## 四、测试执行结果

### 4.1 四层结果

| 层 | 名称 | 通过 | 已知缺口锁定 | 意外通过 | 失败 | 耗时 |
|---|---|---|---|---|---|---|
| L1 | 单元回归 | 68 | 0 | 0 | 0 | 3.61 s |
| L2 | 安全专项 | 87 | 0 | 0 | 0 | 5.78 s |
| L3 | 并发专项 | 15 | 0 | 0 | 0 | 70.04 s |
| **合计** | | **170** | **0** | **0** | **0** | 79.43 s |
| L4 | 压力基准 | 6 场景 | — | — | 0 | 287.21 s |

**基线对比**：v2.0.1 为 117 通过 / 40 缺口锁定 / 4 意外通过 / 0 失败 → 本版 **170 通过 / 0 缺口锁定 / 0 意外通过 / 0 失败**。

> 修复过程中**严格 xfail 的反向报错机制被真实触发 26 次**（XPASS(strict) 被 pytest 判为 FAILED），强制同步了 `docs/TEST_REPORT.md` §4 与 §6。**没有任何缺口是通过"改断言让它过"被放过的。**

### 4.2 关键性能数字

| 场景 | 结果 |
|---|---|
| S1 冷启动 | `import runtime` 2072.47 ms；`build_graph()` 5.50–5.86 ms/次；`detect_language` 首 12.64 ms / 均 0.54 ms |
| S2 稳态 200 条 | 墙钟 6.234 s，吞吐 **1924.92 条/分**，P50/P95/P99 = 31.02 / 44.09 / 46.23 ms |
| S3 十倍突刺 16 线程 | 200/200 完成，**错误 0**，吞吐 1925.61/分，P50 **455.53 ms（较稳态劣化 14.7 倍）** |
| S4 慢消费者 | 吞吐降至 686.34/分，**无背压机制**，内存峰值 1.70 MB |
| S5 幂等竞态（确定性） | **16 线程仅 1 次授予，重复认领 0 次**（修复前 16 次授予 / 15 次重复） |
| S5b 反馈序号竞态 | **16 个 id 全不撞号**（修复前全撞成 16） |
| S6 数据量级 1000 条 | 常驻 12.79 MB / 峰值 13.16 MB，**13.1 KB/条**，10 万条外推 ≈ 1.31 GB |

> **数字口径**：全部在 `StubLLM` + 占位种子下测得，衡量的是「Eva 链路自身开销」，**不等于接真实模型后的端到端响应时间**。引用时必须带这个前提。跨机器负载存在 ±30% 波动。

---

## 五、缺陷状态

| 状态 | 编号 | 数量 |
|---|---|---|
| **已修复** | D-01 ~ D-09、D-11 | 10 |
| **开放（工程债）** | D-10、D-12 ~ D-19 | 9 |

完整 19 项缺陷清单见 `docs/TEST_REPORT.md` §6。

---

## 六、仍阻塞上线的事项

### 6.1 需业务方输入（Q-01 ~ Q-08，不可代填）

出处：`docs/PRD.md` §14.2。**这 8 项均为需外部提供的真实业务数据、凭据或业务判断，文档中一律留占位并标注，实施阶段不得由 AI 或开发自行编造填充。** 本版未推进、也无法代为推进。

### 6.2 可独立推进的工程债（P-1 ~ P-6）

| 序号 | 事项 | 对应缺陷 |
|---|---|---|
| P-1 | 图形编译缓存、仓储落库、有界队列与背压 | D-12、D-13、D-14 |
| P-2 | 换用轻量语言检测方案，或改为按需加载 | D-15 |
| P-3 | 置信度改为模型输出并与白名单阈值解耦 | D-16 |
| P-4 | 接入 CI，测试全量进流水线 | D-18 |
| P-5 | `on_event` 迁到 lifespan；启动不再预跑样本 | D-17、D-19 |
| P-6 | 看板指标改为真实数据驱动 | D-10 |

---

## 七、部署注意事项（本版有破坏性变更）

| 变更 | 影响 | 必做动作 |
|---|---|---|
| `ALLOW_UNSIGNED_WEBHOOKS` 默认改为 `false` | 原本依赖"不签名也能收"的本地联调会开始被拒 | 本地联调需显式设 `ALLOW_UNSIGNED_WEBHOOKS=true`；生产保持 `false` |
| 业务接口开始要求 Bearer 令牌 | 所有 `/api/*` 调用会返回 401 | **必须**配置 `EVA_API_TOKENS`；不配置则一律 401（这是有意的 fail-closed） |
| `ALIBABA_WEBHOOK_SECRET` 未配置时拒绝服务 | 原本无密钥也能收 webhook 的部署会中断 | **必须**配置渠道密钥 |
| 缺少 `reject_reason` 不再报错 | `escalate` / `spam` 时缺理由改为写入缺省值 `其他` | 无需动作；打回分布统计口径不变 |

**环境变量清单**（详见 `.env.example`）：

```bash
# 必填 —— 业务接口令牌，JSON 对象 { "令牌": "角色名" }
EVA_API_TOKENS={"tok-sales":"sales_rep","tok-manager":"sales_manager","tok-compliance":"compliance","tok-admin":"admin","tok-auditor":"auditor"}

# 必填 —— 渠道签名密钥
ALIBABA_WEBHOOK_SECRET=

# 保持 false
ALLOW_UNSIGNED_WEBHOOKS=false
```

---

## 八、复现方法

```bash
# 1. 装依赖（lingua 体积大，建议用分块并发下载）
uv pip install -e . --index-url https://mirrors.aliyun.com/pypi/simple/

# 2. 跑全部四层测试 + 压力基准（约 7 分钟）
./.venv/Scripts/python.exe scripts/run_test_suite.py

# 3. 只跑压测
./.venv/Scripts/python.exe scripts/bench.py

# 4. 单看确定性竞态
./.venv/Scripts/python.exe -m pytest tests/test_concurrency.py -v -p no:cacheprovider

# 5. 文档一致性门禁
./.venv/Scripts/python.exe scripts/check_docs_consistency.py

# 6. 产物
#   evals/runs/test_suite_<时间戳>.json   四层测试汇总
#   evals/runs/bench_<时间戳>.json        压测明细
#   docs/evidence/                       本次发布的最终产物快照
```

**测试环境**：Windows 10.0.26300 / i5-13500H 12C16T / 31.7 GB RAM / CPython 3.12.14 / `fastapi 0.162` / `langgraph 1.2.18` / `pydantic 2.14` / `lingua-language-detector 2.2.0`；未配置模型密钥，走 `StubLLM`。

---

## 九、已知不覆盖项

| 未覆盖项 | 原因 |
|---|---|
| Postgres + pgvector 真实检索 | 本机未运行 Docker/Postgres；`db/postgres.py` 在运行时根本未被接线（UP-03） |
| Redis 真实幂等 | 本机无 Redis 实例；`build_dedupe()` 已确认降级为进程内存储 |
| 真实模型调用 | 未配置 `LLM_API_KEY`，分类与重排走规则桩；**所有性能数字测的是链路自身开销，不是模型延迟** |
| 真实询盘分布 | 无真实样本（Q-02 未补齐），评测语料仍为 4 条合成样本（UP-06） |
| 多进程 / 多副本部署 | 当前实现为单进程内存架构，不存在多副本场景 |
| 前端人审台交互 | 仓库无前端代码 |

---

## 十、文档索引

| 文档 | 什么时候读 |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | 为什么存在、做什么、相比竞品处于什么位置、如何验收 |
| [`docs/实施计划.md`](docs/实施计划.md) | 先做什么、依赖关系、每道闸门怎么过、上线清单 |
| [`docs/API.md`](docs/API.md) | 对接服务、错误码、权限点、鉴权落地说明 |
| [`docs/CONTRACT.md`](docs/CONTRACT.md) | **写代码之前** —— 依赖规则、不变量、测试要求、审核清单 |
| [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | 本次测试的完整报告：环境、方法、用例、压测、缺陷、Gate、复现 |
| [`docs/RELEASE_NOTES_v2.0.md`](docs/RELEASE_NOTES_v2.0.md) | v2.0 文档集发布说明（首轮测试与 24 项差距清单） |
| [`docs/RELEASE_NOTES_v2.0.2.md`](docs/RELEASE_NOTES_v2.0.2.md) | 本文件 |
| [`scripts/check_docs_consistency.py`](scripts/check_docs_consistency.py) | 改了文档，想证明它与其他文档仍然一致 |
