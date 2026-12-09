# Eva · 多語種詢盤回覆 Agent

<p align="center">
  <b>語言：</b>
  <a href="./README.md">英文</a> ·
  <a href="./README.zh-CN.md">簡體中文</a> ·
  <a href="./README.zh-TW.md">繁體中文</a> ·
  <a href="./README.fr.md">法文</a> ·
  <a href="./README.es.md">西班牙文</a> ·
  <a href="./README.pt-BR.md">葡萄牙文（巴西）</a> ·
  <a href="./README.ar.md">阿拉伯文</a> ·
  <a href="./README.de.md">德文</a>
</p>

> 專為出口型製造商設計的詢盤處理 Agent。它全天候接住進來的貿易詢盤，以買方自己的語言草擬回覆，並且**當數字或憑證可能有誤時，絕不自行寄出任何內容。**
>
> **儲存庫狀態：** `main` 上的程式碼是 V1.0 骨架版。V2.0 升級計畫写在 [`docs/PRD.md`](docs/PRD.md)，並在 [`docs/实施计划.md`](docs/实施计划.md) 中追蹤。實際可運作的部分請見 [目前狀態](#13-current-status)。

| | |
|---|---|
| 文件版本 | v1.0 |
| 專案版本 | Eva V2.0（規劃升級中） |
| 基線提交 | `7277a23`（2026-10-27） |
| 技術堆疊 | Python 3.11 · FastAPI · LangGraph · Postgres + pgvector · Redis · Next.js |

---

## 1. 這是什麼

**三句話說明**：

1. 它接收來自 Alibaba.com、電子郵件與 WhatsApp 的貿易詢盤，辨識買方的語言，並查詢相符的產品、報價與認證記錄。
2. 它以買方自己的語言寫出一份回覆草稿，草稿中的每一筆金額都能追溯回報價表的某一列。
3. 它會跑完十二條紅線規則，任何內容要離開公司前都必須先通過。**出現報價、新客戶，或任何一條紅線命中，都交由人審——絕不自動寄出。**

### 能力表

| 能力 | 狀態 | 說明 |
|---|---|---|
| 多渠道接入 | `main` 上僅支援 Alibaba；V2.0 新增電子郵件與 WhatsApp，共三個渠道 | 簽章驗證、冪等、會話聚合 |
| 語言辨識 | 13 種已驗證語言、24 個市場文化檔案 | 巴西強制使用 `pt-BR`；葡萄牙文輸出禁用西語觸發詞 |
| 報價溯源 | 每筆金額都必須等於引用的報價列 | 查不到時記錄缺口——絕不推估 |
| 認證檢查 | 12 類認證，過期者排除 | 虛假的認證宣稱會被剝除並上報 |
| 紅線閘門 | 12 條規則，全部 fail-closed（未通過即拒絕） | 規則拋出例外時一律視為命中 |
| 本地化 | 8 個確定性步驟，不呼叫模型 | 術語、單位、貨幣、日期、稱謂、問候語、節假日、長度 |
| 人審主控台 | 一個畫面提供所有決策所需的資訊 | 可用鍵盤操作、一鍵採納、不需二次確認 |
| 回饋閉環 | 人工改稿回流到 few-shot，權重高於歷史語料 | 固定 14 種退回理由，不接受自由文字 |
| 評測門禁 | 60 條案例的測試集，兩層門禁 | 合成測試分數明確不得作為上線依據 |
| kill switch | 全域 / 語言 / 國家 / 業務員 | 新詢盤在 30 秒內轉為人審 |

---

## 2. 架構

```mermaid
graph TB
    subgraph CH["接入層"]
        AL[Alibaba.com]
        ML[電子郵件 IMAP]
        WA[WhatsApp]
        AD["渠道適配器<br/>驗簽 · 歸一化"]
    end
    subgraph GOV["接入治理層"]
        DEDUP["冪等去重"]
        SPAM["反垃圾分級"]
        SESS["會話聚合"]
    end
    subgraph AGENT["Agent 主鏈 · LangGraph 11 節點"]
        direction LR
        N1[歸一化] --> N2[意圖] --> N3[分級] --> N4[客戶] --> N5[檢索]
        N5 --> N6[規劃] --> N7[生成] --> N8[本地化] --> N9[紅線] --> N10[路由] --> N11[落庫]
    end
    subgraph DATA["知識與規則"]
        PG[("Postgres + pgvector<br/>報價 · 認證 · 術語 · 文化檔案")]
        GL["12 條紅線規則"]
        CP["文化檔案 · 24 個市場"]
    end
    subgraph OPS["人審與營運"]
        QC[待審佇列]
        DASH[看板]
        AUDIT[審計記錄]
        KS[kill switch]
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

**分層原則**：紅線層只做判定，知識層只產出事實，生成層只撰寫文字，本地化層只套用確定性轉換，路由層只決定動作。完整規則見 [`docs/CONTRACT.md`](docs/CONTRACT.md)。

---

## 3. 核心流程

### 3.1 一則詢盤的完整流程

```mermaid
flowchart TD
    A[詢盤抵達] --> B{簽章有效?}
    B -- 否 --> B1[拒絕並記錄審計]
    B -- 是 --> C{已處理過?}
    C -- 是 --> C1[回傳重複標記]
    C -- 否 --> D[歸一化]
    D --> E[反垃圾分級]
    E --> F{D 級?}
    F -- 是 --> F1[歸檔並留存軌跡]
    F -- 否 --> G[聚合會話歷史]
    G --> H[意圖與線索分級]
    H --> I[客戶比對與語言決策]
    I --> J[檢索 報價 · 認證 · 術語 · few-shot]
    J --> K{報價列唯一命中?}
    K -- 否 --> K1[記錄缺口 不推估]
    K -- 是 --> L[規劃應答要點與至多 2 條追問]
    L --> M[以目標語言生成]
    M --> N[本地化 8 步]
    N --> O[十二條紅線 fail-closed]
    O --> P{命中?}
    P -- 是 --> P1[剝除或拒絕]
    P -- 否 --> Q[路由]
    P1 --> Q
    Q --> R{動作}
    R -- 自動寄出 --> S[在客戶當地發送時段內寄出]
    R -- 人審 --> T[排入待審佇列]
    R -- 升級 --> U[交由合規處理]
    R -- 拒絕 --> V[歸檔]
    S --> W[落庫並寫入審計]
    T --> W
    U --> W
    V --> W
```

### 3.2 本地化八個步驟

```mermaid
flowchart LR
    L1[1 術語鎖定] --> L2[2 單位] --> L3[3 貨幣] --> L4[4 日期]
    L4 --> L5[5 稱謂] --> L6[6 時段問候] --> L7[7 節假日] --> L8[8 長度]
    L8 --> T["輸出 localize_trace<br/>在人審主控台可見"]
```

每個步驟都會寫入 `localize_trace`，因此審核者可以清楚看到某份草稿究竟套用了哪些轉換。

---

## 4. 關鍵時序

```mermaid
sequenceDiagram
    participant B as 買方
    participant CH as 渠道
    participant API as API
    participant AG as Agent
    participant LLM as 模型
    participant GR as 紅線閘門
    participant DB as Postgres
    participant R as 業務員
    participant UI as 人審主控台

    B->>CH: 詢盤(德語 含型號 數量與交期)
    CH->>API: Webhook 回呼
    API->>API: 驗簽與冪等判定
    API->>AG: 投遞
    AG->>DB: 載入會話脈絡
    AG->>AG: 抽取 · 分級 · 語言決策
    AG->>DB: 檢索報價與認證
    AG->>LLM: 以目標語言生成
    LLM-->>AG: 德語草稿
    AG->>AG: 本地化 8 步
    AG->>GR: 十二條紅線
    GR-->>AG: 命中集合
    AG->>AG: 路由(有報價必人審)
    AG->>DB: 落庫決策與紅線事件
    AG->>UI: 加入待審佇列
    API-->>CH: 包絡回應
    R->>UI: 開啟佇列
    UI-->>R: 原文 · 草稿 · 引用列 · 缺口 · 紅線 · 軌跡
    R->>UI: 編輯並採納
    UI->>DB: 寫入回饋(原稿 終稿 差異與理由)
    DB->>DB: 改稿進入 few-shot 權重高於歷史
```

---

## 5. 快速開始

### 5.1 環境需求

Python 3.11 或 3.12、[`uv`](https://docs.astral.sh/uv/)、Node.js 20、Docker。

### 5.2 啟動方式

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

在第二個終端機中：

```bash
cd apps/console
npm install
npm run dev
```

開啟 `http://127.0.0.1:3000/review`。佇列中有三則佔位詢盤：一封德文郵件、一則英文的 Alibaba 詢盤，以及一則巴西葡萄牙文的 WhatsApp 訊息。

### 5.3 冒煙測試

```bash
# one sample
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json

# push the same Alibaba payload twice; the second returns {"duplicate": true}
uv run python -m eva_core.agent.run --sample docs/inbound_samples/en_alibaba.json

# evaluation gate (V2.0)
uv run python -m eva_evals.run --gate
```

### 5.4 開始使用真實資料之前

1. 把真實的 `products.csv`、`quotes.csv`、`certifications.csv` 與 `glossary.csv` 放進 `data/seeds/`——**不要**放進 `_synthetic`。
2. 在 `docs/inbound_samples/` 中準備至少三則脫敏的真實詢盤。
3. 確認至少三位業務員會參與人審。
4. 依 [`docs/实施计划.md`](docs/实施计划.md) §8 逐項走完上線清單。

> **佔位資料模式**：自動發送在程式碼中強制關閉，讀取時會寫入 `[SYNTHETIC DATA]` 標記，草稿只能進入人審。**絕不可用於真實報價。**

---

## 6. 目錄結構與資料卷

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

**資料卷**：`data/`（語料，保存於主機）、Docker volumes（Postgres 資料、Redis 持久化）。備份對象與還原流程：[`docs/PRD.md`](docs/PRD.md) §12。

---

## 7. 設定

唯一真實來源是 [`docs/PRD.md`](docs/PRD.md) §26。以下是最常修改的項目：

| 參數 | 預設值 | 意義 |
|---|---|---|
| `auto_send_enabled` | false | 自動發送的總開關；佔位資料模式下強制關閉 |
| `auto_send_min_confidence` | 0.85 | 低於此值時決策轉為人審 |
| `auto_send_whitelist_confidence` | 0.9 | 自動發送的白名單置信度下限 |
| `verified_languages` | 13 種語言 | 允許自動發送的語言 |
| `prompt_version` | draft.j2@2026-12-02 | 提示詞版本戳記 |
| `synthetic_data` | true | 佔位資料模式；強制關閉自動發送 |
| `im_send_hour_start` / `end` | 8 / 20 | 即時通訊的發送時段（依客戶當地時間） |
| `guard_reject_max_retries` | 1 | 紅線命中後重新生成次數的上限 |
| `send_retry_max` | 3 | 發送重試次數 |

### 7.1 服務連接埠

| 服務 | 連接埠 |
|---|---|
| API | 8000 |
| 人審主控台 | 3000 |
| 資料庫 | 5432 |
| 快取 | 6379 |

### 7.2 V2.0 目標指標

| 指標 | 目標 |
|---|---|
| 首次回應時間 P50 | 3 分鐘以內 |
| 端到端草稿產出 | P95 在 12 秒以內 |
| 草稿生成 | P95 在 8 秒以內 |
| 人工修改率 | 低於 30% |
| 紅線誤放行 | 0（硬指標，出現一次即回滾） |
| 紅線誤攔率 | 低於 8% |
| 語言誤判率 | 低於 1% |
| 垃圾辨識精確率 | 高於 95% |

---

## 8. 操作手冊

### 8.1 業務員

| 我想要 | 這麼做 |
|---|---|
| 查看今天的詢盤 | 開啟待審佇列；A 類會自動排在最前面 |
| 判斷草稿能不能用 | 看右側三個面板：引用了哪一列報價、缺了什麼、命中哪條規則 |
| 編輯草稿 | 直接就地編輯；左側的原文對照維持不變 |
| 採納並寄出 | 按 `A` 或點擊按鈕——**一次點擊即寄出，沒有確認對話框** |
| 標記為垃圾 | 按 `X` 並選擇一個固定的退回理由 |
| 切換詢盤 | `J` 下一則、`K` 上一則 |

### 8.2 銷售主管

| 我想要 | 這麼做 |
|---|---|
| 掌握整體狀況 | 看板；顯示「資料不足」的指標代表採集失敗，而不是數值為 0 |
| 找出某則詢盤卡在哪 | 從任一指標下鑽到樣本 |
| 提出規則變更建議 | 提交建議；會經過審核並升版——規則絕不直接線上修改 |

### 8.3 合規

| 我想要 | 這麼做 |
|---|---|
| 查詢紅線命中 | 稽核頁面，可依時間、規則與詢盤篩選 |
| 追查某次命中的依據 | 點開檢視草稿、引用的記錄與被剝除的句子 |
| 查看已寄出的內容 | 發送記錄：時間、收件者、符合哪些白名單條件、置信度 |
| 停止自動發送 | 依全域、語言、國家或業務員切換 kill switch |

### 8.4 系統管理員

| 我想要 | 這麼做 |
|---|---|
| 接入新渠道 | 渠道綁定；憑證只存成參照，介面不會回傳 |
| 緊急止血 | kill switch；新詢盤在 30 秒內轉為人審 |
| 回滾提示詞 | 提示詞版本表可回滾到任一歷史版本 |
| 執行評測 | 從管理頁面觸發；失敗會阻擋合併 |

---

## 9. 故障排查

| 症狀 | 可能原因 | 動作 |
|---|---|---|
| 收不到詢盤 | 簽章驗證失敗、冪等誤判，或渠道憑證過期 | 查看稽核頁面的接入拒絕記錄；確認渠道綁定 |
| 草稿沒有價格 | 沒有比對到報價列，或比對到多列 | 查看缺口欄位——**絕不要手工填補價格**；請補齊報價表或向買方確認 |
| 草稿的語言不對 | 語言誤判 | 查看本地化軌跡；若誤判率超過 1%，請補充特徵詞 |
| 草稿一直被退回修改 | 查看前三名的退回理由 | 修正排名第一的理由——對應的規則或語料項目——而不是新增功能 |
| 所有內容都進了人審 | 白名單條件過嚴，或 kill switch 已開啟 | 檢查開關狀態，並確認該語言位於 `verified_languages` 中 |
| 看板指標全部顯示為 0 | 採集失敗 | 缺少的指標會明確標示；顯示的 0 一定是真實的 0 |
| 所有發送都失敗 | 憑證過期、發送時段未開，或死信堆積 | 查看死信表；注意即時通訊只在當地時間 08:00 到 20:00 之間發送 |
| 評測突然全紅 | 語料匯入衝突或規則變更 | 先判斷是斷言失敗還是分數下滑——**絕不要為了讓它變綠而修改評測集** |
| 重啟後資料消失 | 仍在使用記憶體中的儲存庫 | 設定 `EVA_REPOSITORY=postgres` 讓寫入落到資料庫；檢查是否已套用遷移 |

**判定順序**：先分類（接入 / 生成 / 規則 / 路由 / 儲存），再動作。跨層猜測只會浪費時間。

---

## 10. 安全與權限

- 所有端點預設拒絕，權限依角色授予（見 [`docs/API.md`](docs/API.md) §1.3）。
- 接入端點以渠道簽章驗證；唯讀稽核角色看不到草稿本文與客戶個資，欄位是由伺服器端裁減，而非在瀏覽器端隱藏。
- 密鑰只從環境變數注入——絕不儲存、不寫入記錄，也不在錯誤訊息中回傳。
- 客戶電子郵件在記錄中會局部遮罩；電話號碼只保留後四碼。
- 紅線為 fail-closed（未通過即拒絕）：**任何規則例外都視為命中**，因為多攔一次的成本遠低於放行一次。
- 若讀不到 kill switch 的狀態，就視為全域關閉。漏發一次比誤發一次好。

---

## 11. 備份與還原

| 層級 | 資料 | RTO | RPO | 方式 |
|---|---|---|---|---|
| L1 關鍵 | 報價、認證、規則版本、提示詞版本 | 30 分鐘 | 15 分鐘 | 基礎備份加上 WAL 封存 |
| L2 重要 | 詢盤、草稿、紅線事件、發送記錄 | 2 小時 | 1 小時 | 每日完整備份加上 WAL |
| L3 一般 | 回饋、few-shot 池、評測記錄 | 8 小時 | 24 小時 | 每日完整備份 |

> **不要直接複製資料庫目錄當成備份。** WAL 與共用緩衝區狀態會不一致，還原後將靜默損毀。請使用資料庫自帶的備份工具，並在每次還原後驗證列數與引用一致性。

---

## 12. 文件地圖

| 文件 | 何時閱讀 |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | 想知道為什麼要做這個、它做什麼、相較競品的位置，以及驗收方式 |
| [`docs/实施计划.md`](docs/实施计划.md) | 想知道先做哪一項、依賴關係、各道關卡如何通過，以及上線清單 |
| [`docs/API.md`](docs/API.md) | 要對接服務，或需要錯誤碼與權限點 |
| [`docs/CONTRACT.md`](docs/CONTRACT.md) | **動手寫程式之前**——依賴規則、不變量、測試要求與審核清單 |
| [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | 你想看完整測試報告：範圍、方法、256 條用例、壓測結果、20 項缺陷與放行 Gate |
| [`docs/RELEASE_NOTES_v2.0.2.md`](docs/RELEASE_NOTES_v2.0.2.md) | 你想看關掉八道閘門那版的發布說明：改了什麼、怎麼部署、還剩什麼阻塞上線 |
| [`docs/RELEASE_NOTES_v2.1.0.md`](docs/RELEASE_NOTES_v2.1.0.md) | 你想看加入落庫、背壓與圖編譯快取那一版的說明：改了什麼、怎麼部署、202/429 回應語意 |
| [`docs/RELEASE_NOTES_v2.2.0.md`](docs/RELEASE_NOTES_v2.2.0.md) | 你想看接入持續整合流水線那一版的說明：改了什麼、防假綠守衛怎麼攔、CI 抓到的真實相依缺陷、分支保護怎麼設 |
| [`scripts/check_docs_consistency.py`](scripts/check_docs_consistency.py) | 你改過某份文件，想證明它仍與其他文件一致 |

---

## 13. 目前狀態

### 13.1 升級範圍

V2.0 相較基線共涵蓋 **24 項**升級，分為四類：5 項阻斷級、8 項能力級、8 項工程品質級，以及 3 項能力擴充級。每一項都有負責人與執行階段。含佐證的完整清單見 [`docs/PRD.md`](docs/PRD.md) §5.1。

### 13.2 功能完成度

| 模組 | 狀態 | 說明 |
|---|---|---|
| 渠道接入 | 部分 | Alibaba 已接線；電子郵件與 WhatsApp 於 M2 階段加入 |
| 抽取與檢索 | 部分 | 型號抽取為硬編碼；帳戶等級與線索分級尚未拆分 |
| 生成 | 骨架 | 目前為硬編碼模板；V2.0 接入目標語言模型 |
| 紅線 | 大致可用 | 十二條規則已實作且為 fail-closed；認證剝除的覆蓋範圍需要擴大 |
| 本地化 | 部分 | 八步框架已建立；術語翻譯與時段問候尚未真正生效 |
| 儲存 | 雙後端 | `EVA_REPOSITORY` 選記憶體或 Postgres；v2.1.0 已把 Postgres 通路端到端接通 |
| 人審主控台 | 可用 | 佇列與看板已可運作；指標仍需改為真實計算 |
| 評測 | 骨架 | 目前的門禁以常數評分；V2.0 將其重建為三層測試集 |
| 授權 | 無 | V2.0 補上五角色權限模型 |

### 13.3 已知限制

1. **佔位資料**：隨附的每一列都是虛構的。價格、認證編號與憑證編號僅為示意，絕不可用於真實報價。
2. **自動發送預設為關閉**：這是設計決策，不是缺陷。
3. **評測分數不可作為上線依據**：合成集與反向生成集相對真實分布會偏樂觀。報告的第一頁會帶上這項警語。
4. **多輪上下文僅涵蓋同一個會話**：跨會話的客戶歷史尚未聚合。
5. **唯讀稽核角色看不到草稿本文**：這是刻意的存取控制，不是缺陷。
6. **程式碼閘門已關，但仍不是正式服務**：v2.0.2 修復了全部八道上線閘門（G-1~G-8）——業務介面全部接入驗證、Webhook 簽章預設開啟、兩處並行競態已閉合、注入模式表擴到涵蓋十種語言的 33 條規則。v2.1.0 又補上三道規模化閘門（G-9~G-11）：編譯好的圖被快取複用而不是每則訊息重編一次，儲存可落庫到 Postgres，慢消費者撞上有界佇列而不是無限增長。v2.2.0 再補上持續整合這道閘門（G-12）：每次提交都要跑三道檢查——文件閘門、對著真實 PostgreSQL 的三層測試、覆蓋率——並且分支規則擋住沒跑綠的合併。測試全綠：256 條用例、0 失敗、0 缺口鎖定。真正阻塞上線的已經不是程式碼安全性，而是缺失的輸入：八項決策仍需真實業務資料與憑證（見 §14），另有一項工程債待清（241 MB 的語言偵測相依）。本版的 P-3 增量包又補上啟動淨化閘門（G-13）：`on_event` 遷到 `lifespan`，預跑樣本改為預設關閉。D-20 專案修復讓文件化的 `EVA_*` 環境變數全部生效（G-14）。P-6 增量包又補上看板指標閘門（G-15）：每項指標都給出目標值與實測值，無資料來源的指標顯式回傳 null 而非硬編碼字串。P-5 增量包又補上置信度解耦閘門（G-16）：路由產出的置信度不再等於白名單閾值，該項檢查才真正具備篩選能力。完整報告見 [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md)；請把這份程式碼當成已加固的骨架，而非正式服務。

### 13.4 不在範圍內

潛客開發、主動拓展、自動追蹤序列、獨立網站與各語言專屬 URL、報價審批流程、合約與收款、匯率換算，以及提示詞自動最佳化。

---

## 14. 待決事項

仍有八項決策需要本儲存庫以外的資訊。每一項都會阻擋特定階段，而且**任何人——人或模型——都不得捏造這些數值**。

| ID | 項目 | 需求來源 | 阻擋 |
|---|---|---|---|
| Q-01 | 真實且脫敏的報價、認證、產品與術語表 | 業務 | M0 資料遷移與所有評測 |
| Q-02 | 三種語言合計至少三則脫敏的真實詢盤 | 業務 | 評測測試集中的真實分布區段 |
| Q-03 | 至少三位業務員的書面確認 | 業務主管 | 第一階段上線 |
| Q-04 | 渠道憑證（Alibaba app key、信箱 IMAP、WhatsApp app secret） | IT | M2 渠道整合 |
| Q-05 | 模型服務的選擇與每月預算上限 | 決策負責人 | 技術選型與資源預算 |
| Q-06 | 告警通道（WeCom 或 DingTalk webhook） | IT | FR-08 告警 |
| Q-07 | 憑證編號格式與檢查位規則 | 合規 | FR-03.7 剝除邏輯 |
| Q-08 | 24 個市場文化檔案中標記為未驗證的欄位 | 業務 | M3 語種開放 |

---

## 15. 參與開發與驗證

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

文件檢查器會跑四層檢查：引用存在性、語意對齊、數字一致性，以及章節編號唯一性。它與本儲存庫自身文件集使用的是同一道關卡。

---

## 16. 語言

本 README 是英文母版。翻譯版本放在同層的檔案中，並透過同一道一致性關卡保持同步。

<p align="center">
  <a href="./README.md">英文</a> ·
  <a href="./README.zh-CN.md">簡體中文</a> ·
  <a href="./README.zh-TW.md">繁體中文</a> ·
  <a href="./README.fr.md">法文</a> ·
  <a href="./README.es.md">西班牙文</a> ·
  <a href="./README.pt-BR.md">葡萄牙文（巴西）</a> ·
  <a href="./README.ar.md">阿拉伯文</a> ·
  <a href="./README.de.md">德文</a>
</p>

---

## 授權條款

本儲存庫中的程式碼與文件採用 MIT 授權。隨附的佔位資料皆為合成資料，不帶任何真實商業價值。
