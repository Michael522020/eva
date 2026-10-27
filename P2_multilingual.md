# Cursor 提示词 P2 · 多语种与文化适配层

> 前置：P1 的 M0–M4 已完成并通过验收。**若 M4 未通过，停止，不要开始本阶段。**
> 本阶段只做「把英语回复升级为按国别文化习惯的母语回复」，不重构 Agent 主图。

---

## 0. 本阶段目标

P1 结束时 Eva 能出多语种草稿，但大概率是「语法正确但像翻译腔」的稿子。真正决定买家回复率的是三件事：

1. **语言对**：用买家的语言，而不是英语。
2. **语境对**：用买家所在市场的商务语域（敬语层级、直接/委婉、价格表述方式）。
3. **细节对**：单位、货币、日期、称谓、问候时间、宗教与节假日避开。

这三件事做完，回复率才可能从「行业平均」上到 55% 这一档。

---

## 1. 前置检查

1. P1 的 `tests/test_agent_e2e.py` 全绿。
2. `packages/eva_core/agent/prompts/draft.j2` 存在，且当前只走英语或单语种。
3. `data/seeds/glossary.csv` 至少 20 行真实术语。
4. `kb_replies` 表已存在（P1 §4.5）。若是空表，本阶段允许先将 few-shot 降级为「仅结构化要求」，但必须在输出中标注 `few_shot_missing: all`。

**缺 1 或 2 → 停止，不要开始本阶段。**

注意：`data/culture_profiles.yaml` 是**本阶段的产物**，不是前置条件。若文件已存在（可能是旧版本），先读取并在其基础上扩展，不要覆盖已有的正确内容；若不存在，按 §3 结构新建。

---

## 2. 语言决策链（Language Resolution）

在 `identity/lang_detect.py` 增加 `resolve_reply_language()`，优先级严格按此顺序：

```
1. customer.language_pref（客户历史沟通语言，最高优先）
   —— 例外：若本条消息明确切换了语言且长度 > 30 词，改为跟随本条语言，并更新 language_pref
2. 本条消息主语言（lingua + LLM 兜底）
3. country_code → 默认语言映射（见 §3 表）
4. 兜底英文
```

**必须处理的边界：**

| 场景 | 处理 |
|---|---|
| 巴西客户 | 葡语 `pt-BR`，**绝不能是西班牙语 `es`**。这是外贸最高频的低级错误，必须在测试中断言 |
| 墨西哥/阿根廷/西班牙 | `es`，但用词有别（墨西哥 `computadora`、西班牙 `ordenador`），按 `country_code` 细分 |
| 阿拉伯语 | 用 `ar` 但不使用方言（避免埃及土语），MSA 现代标准阿拉伯语最稳 |
| 中文客户（港台/新马） | 简体 vs 繁体按地区判断；新加坡可用英文 |
| 印地语/英语混写 | 识别主语言；印度 B2B 通常英语即可，但若客户写印地语则回印地语 |
| 土耳其语 | `tr`，注意 İ/ı 大小写规则，不能用英文 `i` 替代 |
| 越南语/泰语 | 必须正确带声调符号，`unicodedata` 校验 NFC 归一 |
| 俄语/乌克兰语 | 严格区分 `ru` 与 `uk`，二者不可互换（政治敏感，选错直接丢单） |
| 短消息 < 5 词（如 "price?"） | 不判语言，直接用 `language_pref` 或国家默认 |

---

## 3. `data/culture_profiles.yaml` 结构

每个国家/地区一个 profile，字段固定。**这是配置，不是 prompt**，便于业务人员自己维护。

```yaml
DE:
  languages: [de, en]
  formality: high            # high | medium | low
  address_form: "Sie"        # 德语敬称
  style: 技术优先、直接、克制
  must_include: [技术参数, 认证(CE/RoHS), 精确交期, 包装与物流细节]
  avoid: [夸张形容词("世界第一"/"最好的"), 模糊交期, 电话硬推销, 过度寒暄]
  price_talk: 给明确单价与阶梯价，不预留虚高谈判空间（德国买家反感"来谈价"）
  greeting_by_time: true
  weekend: [SA, SU]
  holidays: [复活节, 圣诞, 8月暑期休假季(交期需加2-3周)]
  units: metric
  currency: EUR
  notes: 回复要像工程文档；附件优先给 datasheet 而非宣传册
```

**必须至少覆盖这 12 个市场**（占中国出口询盘大头）：`DE` `US` `GB` `FR` `IT` `ES` `BR` `MX` `RU` `AE` `SA` `IN`，另加 `JP` `KR` `TR` `VN` `TH` `ID` `NG` `ZA` `PL` `NL` `AU` `CA`。

**几个必须写对、写错了业务会出事的点：**

- **中东（AE/SA）**：`weekend: [FR, SA]`（不是 SA/SU）；斋月期间避免催单与"促销"话术；称谓用 `Mr.` + 姓氏；价格留 3–8% 谈判空间；初次接触不用过于直接。
- **日本（JP）**：`formality: very_high`，必须用敬语（です・ます体以上，商务用 敬語）；拒绝要委婉（「検討させていただきます」），不要直接说 no；决策链长，不要一次催结论。
- **韩国（KR）**：敬语层级，初次用 `귀사`/`담당자님`；重视样品与长期关系。
- **印度（IN）**：价格极度敏感，必须给阶梯价与 MOQ 说明；主动提样品政策；不要报"面议"。
- **巴西（BR）**：WhatsApp 优先于邮件；关系导向，允许少量非业务寒暄；付款条件（`pagamento`）是核心关注点；`pt-BR`。
- **俄罗斯（RU）**：西里尔字母；重耐用性与性价比；提 EAC/GOST 认证；价格锚定要稳，不接受反复拉锯。
- **美国（US）**：`formality: low`，直呼名字，第一段就说清能给什么；偏好明确价格区间与交期；重售后与退换政策。
- **尼日利亚/非洲（NG/ZA）**：付款安全与清关能力是首要疑虑，主动说明可接受的付款方式与单证支持。

---

## 4. Localize 节点（改造 `agent/nodes/localize.py`）

按顺序执行，每一步都是确定性代码，**不调用 LLM**：

1. **术语锁定**：读 `glossary.csv`，`do_not_translate=True` 的项（型号、认证名、公司名、商标）在草稿中出现时必须原样保留；`translations` 列有值则替换为该语种写法。
2. **单位换算**：`imperial → metric` 反向也支持。英寸↔毫米、磅↔千克、加仑↔升、平方英尺↔平方米、华氏↔摄氏。换算保留合理精度（如 1 inch = 25.4 mm，不要写 25.400001）。
3. **货币**：报价币种必须与 `QuoteRule.currency` 一致，**不允许擅自换算成客户本币**（汇率责任在业务员）。若客户明确要求本币，走 `missing_info` 追问，不自行折算。
4. **日期与数字**：按 locale 格式化（DE `31.12.2026`、US `12/31/2026`、JP `2026年12月31日`）；千分位分隔符按 locale；阿拉伯语使用阿拉伯-印度数字需与客户习惯一致（一般商务用西阿拉伯数字即可）。
5. **称谓**：按 `culture_profiles[country].address_form` 生成开头称呼；姓名拆解要注意 `given/family` 顺序（日本、韩国、越南、匈牙利姓在前）。
6. **问候时间**：用 `customer.timezone` 的当前小时判断 `morning/afternoon/evening`；22:00–06:00 不用时间问候，改用中性开场。
7. **节假日避让**：命中客户所在国法定假日或斋月 → 草稿加一句对应的得体问候，且不在这类时段设置"限时优惠"类表达。
8. **长度校准**：德语/日语允许 200–280 词（买家习惯详细）；英语/西语控制 150–220 词；WhatsApp 渠道压到 80 词以内。

**输出**：`localize` 节点必须返回 `localize_trace`，逐项记录做了什么变换（供审计与人审台展示）。

---

## 5. Draft 节点的多语种改写策略

改造 `agent/prompts/draft.j2`：

- prompt 中直接指定 `OUTPUT_LANGUAGE: {resolved_language}`，并注入 `culture_profile` 的关键字段（`style` / `must_include` / `avoid` / `price_talk`）。
- 注入 2–3 条**该语种的历史成功回复**作为 few-shot（来自 `kb_replies` 表，按 `language + intent + tier` 检索）。没有对应语种样本时，**不要用英文样本充数**，改为只给结构化要求，并在 `reason` 里标注 `few_shot_missing:{lang}`。

  `kb_replies` 表的填充方式（本阶段需要落地导入脚本）：从公司历史邮箱/平台后台导出**已成交客户**的往来邮件，只保留业务员**实际发出且客户有正面回应**的回复，脱敏后按 `language / intent / tier / length_words` 打标入库。这张表是 few-shot 质量的唯一来源，不要用模型生成的回复填充它。

  注意区分两张表：`kb_replies` 是**原始历史语料**（上来就有），`few_shot_pool` 是 P3 阶段从人审台回流的**人工修正样本**（越跑越多）。检索时两者合并，`few_shot_pool` 权重更高。
- 明确要求：**不要输出「以下是回复」之类的前缀，不要用 Markdown 标题，不要加 emoji（除非该市场商务习惯接受，如巴西/墨西哥轻量使用可以）。**

**语域校验（新增子步骤）**：draft 产出后，用 `TRIAGE_MODEL` 做一次轻量校验，判断：
- 敬语层级是否匹配（德语 Sie/du、日语敬语、韩语敬语、西语 usted/tú）
- 是否出现 `avoid` 列表里的表达
- 是否出现机器翻译腔的典型特征（过度直译的连接词、错误习语）

不匹配 → 打回 draft 重生成一次（最多 1 次），仍不匹配 → `review` 并在 `risk_flags` 记 `G12_register_mismatch`。

**`G12` 是本阶段新增的第 12 条 Guard 规则**，需要按 P1 §7 的同一契约实现并落 `guard_events`：在 `packages/eva_core/guard/g12_register.py` 写 `check_register()`，同样 fail-closed，同样要有「应拦截/不应拦截」双向单测。不要把它写成 draft 内部的 if 分支。**P1 中 G1–G11 的逻辑本阶段一律不得修改。**

---

## 6. 常见语种陷阱清单（写进 `tests/test_multilingual.py` 的断言）

| 语种 | 陷阱 | 断言方式 |
|---|---|---|
| pt-BR | 与 es 混淆 | 巴西样本输出必须含葡语特征词（`obrigado`/`preço`/`prazo`），且不含西语特征词（`gracias`/`precio`/`plazo`） |
| de | 名词大写、复合词拆分 | 抽查 5 个产品名词首字母大写 |
| ar | 从右到左排版 | 输出 HTML 时 `dir="rtl"`；纯文本段落顺序正确 |
| ja | 敬语缺失 | 必须含敬语标记（`ございます`/`いただ`/`お願い`） |
| ko | 敬语终结词尾 | 必须含 `습니다`/`니다` 类终结 |
| ru | 西里尔字母丢失 | 正则断言不含拉丁字母单词（型号/认证名除外） |
| tr | İ/ı 大小写 | `İstanbul` 不写成 `Istanbul` |
| th/vi | 声调符号丢失 | NFC 归一后仍含组合字符 |
| 全语种 | 型号被翻译 | 草稿中型号字符串与 `products.csv` 完全一致 |

---

## 7. 本阶段产物与验收

**产物：**

- `data/culture_profiles.yaml`（≥24 个市场，字段完整）
- `identity/lang_detect.py::resolve_reply_language`
- `agent/nodes/localize.py`（8 步确定性变换 + `localize_trace`）
- `agent/prompts/draft.j2`（多语种版）
- `tests/test_multilingual.py`、`tests/test_localize.py`

**验收清单：**

- [ ] 24 个市场 profile 字段齐全，`weekend` 与 `holidays` 经人工核对（中东周五周六、以色列周五周六等易错项）
- [ ] 语言决策链 4 级优先级有单测；巴西样本不再被判西语
- [ ] `localize` 8 步各有单测，单位换算有精度用例
- [ ] 术语表中 `do_not_translate` 项在 5 种语种生成结果中均未被翻译
- [ ] 语域校验能拦住「德语用 du」「日语无敬语」两类反例
- [ ] 每种语种的输出长度落在 §4.8 区间内
- [ ] 对比试验：同一批 20 条样本，P1 版 vs P2 版输出，逐条人工评分（语言自然度 / 文化贴合度 / CTA 清晰度），P2 三项均不低于 P1

---

## 8. 固定输出格式

同 P1 §9 四段式（产出文件 / 自测命令与真实输出 / 未完成与存疑 / Open Questions）。

---

## 9. 本阶段禁止事项

1. 禁止为凑齐 24 个市场而编造 `culture_profiles` 内容——**没把握的字段留空并标注 `TODO_VERIFY`**，不要写看起来合理的假知识。
2. 禁止用机器翻译 API 兜底生成草稿。
3. 禁止在 `localize` 里调用 LLM（必须是确定性代码，否则无法单测）。
4. 禁止自行做货币换算。
5. 禁止修改 P1 已通过的 Guard 规则以适配新语种——Guard 与语言无关，若新语种导致 Guard 误判，改 Guard 的判断逻辑（如多语种的正则），不要关掉规则。

---

## 10. 现在开始

先输出 §1 前置检查结果，再给出 §3 文化表你将填充哪些市场的计划（哪些有把握、哪些标 `TODO_VERIFY`），等我确认后开始实现。
