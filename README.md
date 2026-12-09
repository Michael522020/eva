# Eva · Multilingual Inquiry Reply Agent

<p align="center">
  <b>Languages:</b>
  <a href="./README.md">English</a> ·
  <a href="./README.zh-CN.md">简体中文</a> ·
  <a href="./README.zh-TW.md">繁體中文</a> ·
  <a href="./README.fr.md">Français</a> ·
  <a href="./README.es.md">Español</a> ·
  <a href="./README.pt-BR.md">Português (BR)</a> ·
  <a href="./README.ar.md">العربية</a> ·
  <a href="./README.de.md">Deutsch</a>
</p>

> An inquiry-handling agent for export-oriented manufacturers. It picks up inbound trade inquiries around the clock, drafts a reply in the buyer's own language, and **refuses to send anything on its own when a number or a certificate might be wrong.**
>
> **Repository status:** the code on `main` is the V1.0 skeleton. The V2.0 upgrade plan lives in [`docs/PRD.md`](docs/PRD.md) and is tracked in [`docs/实施计划.md`](docs/实施计划.md). See [Current Status](#13-current-status) for what actually works today.

| | |
|---|---|
| Document version | v1.0 |
| Project version | Eva V2.0 (upgrade planned) |
| Baseline commit | `7277a23` (2026-10-27) |
| Stack | Python 3.11 · FastAPI · LangGraph · Postgres + pgvector · Redis · Next.js |

---

## 1. What this is

**In three sentences**:

1. It receives trade inquiries from Alibaba.com, email, and WhatsApp, detects the buyer's language, and looks up the matching product, quote, and certification records.
2. It writes a reply draft in the buyer's own language, and every amount in that draft traces back to one specific row of the quote table.
3. It runs twelve guardrail rules before anything may leave the building. **A quote, a new customer, or any single guardrail hit means a human reviews it — never an automatic send.**

### Capability table

| Capability | Status | Notes |
|---|---|---|
| Multi-channel intake | Alibaba only on `main`; V2.0 adds email and WhatsApp, for three channels in total | Signature check, idempotency, thread aggregation |
| Language detection | 13 verified languages, 24 market culture profiles | `pt-BR` is forced for Brazil; Spanish trigger words are banned in Portuguese output |
| Quote traceability | Every amount must equal the cited quote row | If it cannot be found, the gap is recorded — never estimated |
| Certification check | 12 certification families, expired ones excluded | A false certification claim is stripped and escalated |
| Guardrail gate | 12 rules, all fail-closed | A rule that throws is treated as a hit |
| Localization | 8 deterministic steps, no model calls | Terms, units, currency, dates, salutation, greeting, holidays, length |
| Review console | One screen with everything needed to decide | Keyboard-driven, one-click accept, no second confirmation |
| Feedback loop | Human edits flow back into few-shot, weighted above history | 14 fixed rejection reasons, free text not allowed |
| Evaluation gate | 60-case suite, two gate layers | Synthetic scores are explicitly not a launch criterion |
| Kill switch | Global / language / country / salesperson | New inquiries move to human review within 30 seconds |

---

## 2. Architecture

```mermaid
graph TB
    subgraph CH["Intake"]
        AL[Alibaba.com]
        ML[Email IMAP]
        WA[WhatsApp]
        AD["Channel adapter<br/>verify · normalize"]
    end
    subgraph GOV["Intake governance"]
        DEDUP["Idempotency"]
        SPAM["Spam triage"]
        SESS["Thread aggregation"]
    end
    subgraph AGENT["Agent chain · LangGraph, 11 nodes"]
        direction LR
        N1[normalize] --> N2[intent] --> N3[tier] --> N4[customer] --> N5[retrieve]
        N5 --> N6[plan] --> N7[generate] --> N8[localize] --> N9[guard] --> N10[route] --> N11[persist]
    end
    subgraph DATA["Knowledge and rules"]
        PG[("Postgres + pgvector<br/>quotes · certs · glossary · culture")]
        GL["12 guardrail rules"]
        CP["Culture profiles · 24 markets"]
    end
    subgraph OPS["Review and operations"]
        QC[Review queue]
        DASH[Dashboard]
        AUDIT[Audit log]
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
    KS -. effective .-> N10
```

**Layering rules**: the guardrail layer only decides, the knowledge layer only produces facts, the generation layer only writes prose, the localization layer only applies deterministic transforms, the routing layer only picks an action. Full rules in [`docs/CONTRACT.md`](docs/CONTRACT.md).

---

## 3. Core flow

### 3.1 One inquiry, end to end

```mermaid
flowchart TD
    A[Inquiry arrives] --> B{Signature valid?}
    B -- no --> B1[Reject and audit]
    B -- yes --> C{Already processed?}
    C -- yes --> C1[Return duplicate marker]
    C -- no --> D[Normalize]
    D --> E[Spam triage]
    E --> F{Tier D?}
    F -- yes --> F1[Archive with trace]
    F -- no --> G[Aggregate thread history]
    G --> H[Intent and lead tier]
    H --> I[Customer match and language decision]
    I --> J[Retrieve quotes, certs, terms, few-shot]
    J --> K{Exactly one quote row?}
    K -- no --> K1[Record gap, do not estimate]
    K -- yes --> L[Plan answer points and up to 2 questions]
    L --> M[Generate in target language]
    M --> N[Localize in 8 steps]
    N --> O[Twelve guardrails, fail-closed]
    O --> P{Hit?}
    P -- yes --> P1[Strip or reject]
    P -- no --> Q[Route]
    P1 --> Q
    Q --> R{Action}
    R -- auto send --> S[Send inside customer local window]
    R -- human review --> T[Enqueue for review]
    R -- escalate --> U[Hand to compliance]
    R -- reject --> V[Archive]
    S --> W[Persist and write audit]
    T --> W
    U --> W
    V --> W
```

### 3.2 The eight localization steps

```mermaid
flowchart LR
    L1[1 term lock] --> L2[2 units] --> L3[3 currency] --> L4[4 dates]
    L4 --> L5[5 salutation] --> L6[6 time-of-day] --> L7[7 holidays] --> L8[8 length]
    L8 --> T["emit localize_trace<br/>visible in the review console"]
```

Every step is written to `localize_trace`, so a reviewer can see exactly which transforms were applied to a given draft.

---

## 4. Key sequence

```mermaid
sequenceDiagram
    participant B as Buyer
    participant CH as Channel
    participant API as API
    participant AG as Agent
    participant LLM as Model
    participant GR as Guardrails
    participant DB as Postgres
    participant R as Salesperson
    participant UI as Review console

    B->>CH: Inquiry (German, model + qty + lead time)
    CH->>API: Webhook callback
    API->>API: Verify signature and idempotency
    API->>AG: Enqueue
    AG->>DB: Load thread context
    AG->>AG: Extract, tier, decide language
    AG->>DB: Retrieve quote and certificates
    AG->>LLM: Generate in target language
    LLM-->>AG: German draft
    AG->>AG: Localize in 8 steps
    AG->>GR: Twelve guardrails
    GR-->>AG: Hit set
    AG->>AG: Route (a quote forces human review)
    AG->>DB: Persist decision and guardrail events
    AG->>UI: Add to review queue
    API-->>CH: Enveloped response
    R->>UI: Open queue
    UI-->>R: Source, draft, cited row, gaps, guardrails, trace
    R->>UI: Edit and accept
    UI->>DB: Write feedback (original, final, diff, reason)
    DB->>DB: Edited draft enters few-shot, weighted above history
```

---

## 5. Quick start

### 5.1 Requirements

Python 3.11 or 3.12, [`uv`](https://docs.astral.sh/uv/), Node.js 20, Docker.

### 5.2 Run it

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

In a second terminal:

```bash
cd apps/console
npm install
npm run dev
```

Open `http://127.0.0.1:3000/review`. The queue holds three placeholder inquiries: a German email, an English Alibaba inquiry, and a Brazilian Portuguese WhatsApp message.

### 5.3 Smoke test

```bash
# one sample
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json

# push the same Alibaba payload twice; the second returns {"duplicate": true}
uv run python -m eva_core.agent.run --sample docs/inbound_samples/en_alibaba.json

# evaluation gate (V2.0)
uv run python -m eva_evals.run --gate
```

### 5.4 Before using real data

1. Put the real `products.csv`, `quotes.csv`, `certifications.csv`, and `glossary.csv` into `data/seeds/` — **not** into `_synthetic`.
2. Prepare at least three desensitized real inquiries in `docs/inbound_samples/`.
3. Confirm at least three salespeople will take part in human review.
4. Work through the launch checklist in [`docs/实施计划.md`](docs/实施计划.md) §8.

> **Placeholder-data mode**: automatic sending is forced off in code, reads log `[SYNTHETIC DATA]`, and drafts may only enter human review. **Never use this for a real quotation.**

---

## 6. Directory layout and data volumes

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

**Data volumes**: `data/` (corpus, persisted on the host), Docker volumes (Postgres data, Redis persistence). Backup targets and restore procedure: [`docs/PRD.md`](docs/PRD.md) §12.

---

## 7. Configuration

The single source of truth is [`docs/PRD.md`](docs/PRD.md) §26. The ones you change most:

| Parameter | Default | Meaning |
|---|---|---|
| `auto_send_enabled` | false | Master switch for automatic sending; forced off in placeholder mode |
| `auto_send_min_confidence` | 0.85 | Below this, the decision goes to a human |
| `auto_send_whitelist_confidence` | 0.9 | White-list confidence floor for automatic sending |
| `verified_languages` | 13 languages | Languages allowed to be auto-sent |
| `prompt_version` | draft.j2@2026-12-02 | Prompt version stamp |
| `synthetic_data` | true | Placeholder mode; forces automatic sending off |
| `im_send_hour_start` / `end` | 8 / 20 | Instant-messaging send window in the customer's local time |
| `guard_reject_max_retries` | 1 | Upper bound on regenerating after a guardrail hit |
| `send_retry_max` | 3 | Send retry count |

### 7.1 Service ports

| Service | Port |
|---|---|
| API | 8000 |
| Review console | 3000 |
| Database | 5432 |
| Cache | 6379 |

### 7.2 V2.0 target metrics

| Metric | Target |
|---|---|
| First response time P50 | Under 3 minutes |
| End-to-end draft production | P95 under 12 seconds |
| Draft generation | P95 under 8 seconds |
| Human edit rate | Under 30% |
| Guardrail false pass | 0 (hard metric, one occurrence triggers rollback) |
| Guardrail false block | Under 8% |
| Language misdetection rate | Under 1% |
| Spam detection precision | Above 95% |

---

## 8. Operations manual

### 8.1 Salesperson

| I want to | Do this |
|---|---|
| See today's inquiries | Open the review queue; tier A sorts to the top |
| Judge whether a draft is usable | Read the three panels on the right: which quote row was cited, what is missing, which rule fired |
| Edit a draft | Edit in place; the source text on the left stays put |
| Accept and send | Press `A` or click the button — **one click sends, no confirmation dialog** |
| Mark as spam | Press `X` and pick one of the fixed rejection reasons |
| Move between inquiries | `J` for next, `K` for previous |

### 8.2 Sales lead

| I want to | Do this |
|---|---|
| See the overall picture | Dashboard; a metric showing "data unavailable" means collection failed, not zero |
| Find where an inquiry is stuck | Drill down from any metric into the sample |
| Propose a rule change | Submit a proposal; it goes through review and a version bump — rules are never edited live |

### 8.3 Compliance

| I want to | Do this |
|---|---|
| Look up guardrail hits | Audit page, filterable by time, rule, and inquiry |
| Trace one hit | Open it to see the draft, the cited records, and the stripped sentences |
| See what was already sent | Send log: time, recipient, which white-list conditions were met, confidence |
| Stop automatic sending | Toggle the kill switch by global, language, country, or salesperson |

### 8.4 Administrator

| I want to | Do this |
|---|---|
| Connect a channel | Channel bindings; credentials are stored as references and never echoed back |
| Emergency stop | Kill switch; new inquiries move to human review within 30 seconds |
| Roll back a prompt | Prompt version table supports rollback to any historical version |
| Run the evaluation | Trigger it from the admin page; a failure blocks the merge |

---

## 9. Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| No inquiries arrive | Signature failure, false idempotency hit, or expired channel credentials | Check intake rejections in the audit page; verify the channel binding |
| The draft has no price | No quote row matched, or more than one matched | Read the gap field — **never fill in a price by hand**; either complete the quote table or ask the buyer |
| The draft is in the wrong language | Language misdetection | Read the localize trace; if the error rate exceeds 1%, add feature words |
| Drafts keep coming back for editing | Check the top three rejection reasons | Fix the number one reason — a rule or a corpus entry — instead of adding features |
| Everything lands in human review | White-list too strict, or the kill switch is on | Check the switch state and confirm the language is in `verified_languages` |
| Dashboard metrics all show zero | Collection failure | Missing metrics are labelled explicitly; a displayed 0 is always a real 0 |
| All sends fail | Expired credentials, send window not open, or a dead-letter backlog | Check the dead-letter table; note that instant messaging only sends between 08:00 and 20:00 local time |
| The evaluation suddenly goes red | Corpus import conflict or a rule change | Determine whether it is an assertion failure or a score drop — **never edit the evaluation set to turn it green** |
| Data disappears after a restart | Still using the in-memory repository | Set `EVA_REPOSITORY=postgres` so writes go to the database; check whether the migration was applied |

**Triage order**: classify first (intake / generation / rules / routing / storage), then act. Guessing across layers wastes time.

---

## 10. Security and permissions

- Every endpoint denies by default; permissions are granted per role (see [`docs/API.md`](docs/API.md) §1.3).
- Intake endpoints authenticate with channel signatures; the read-only auditor role cannot see draft bodies or customer PII, and the field set is trimmed server-side rather than hidden in the browser.
- Secrets are injected from environment variables only — never stored, logged, or echoed in errors.
- Customer emails are partially masked in logs; phone numbers keep only the last four digits.
- Guardrails are fail-closed: **any rule exception is treated as a hit**, because over-blocking once is cheaper than letting one through.
- If the kill-switch state cannot be read, it is treated as globally off. Missing a send beats sending something wrong.

---

## 11. Backup and recovery

| Tier | Data | RTO | RPO | Method |
|---|---|---|---|---|
| L1 critical | Quotes, certifications, rule versions, prompt versions | 30 minutes | 15 minutes | Base backup plus WAL archiving |
| L2 important | Inquiries, drafts, guardrail events, send log | 2 hours | 1 hour | Daily full backup plus WAL |
| L3 ordinary | Feedback, few-shot pool, evaluation records | 8 hours | 24 hours | Daily full backup |

> **Do not copy the database directory as a backup.** WAL and shared-buffer state will be inconsistent and the restore will be silently corrupt. Use the database's own backup tooling, and verify row counts and citation consistency after every restore.

---

## 12. Documentation map

| Document | Read it when |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | You want to know why this exists, what it does, where it sits against competitors, and how it is accepted |
| [`docs/实施计划.md`](docs/实施计划.md) | You want to know what to build first, the dependencies, how each gate is passed, and the launch checklist |
| [`docs/API.md`](docs/API.md) | You are integrating against the service, or need the error codes and permission points |
| [`docs/CONTRACT.md`](docs/CONTRACT.md) | **Before writing code** — dependency rules, invariants, test requirements, review checklist |
| [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | You want the full test report: scope, method, 256 cases, load results, the 20 defects, and the go-live gates |
| [`docs/RELEASE_NOTES_v2.0.2.md`](docs/RELEASE_NOTES_v2.0.2.md) | You want the notes for the release that closed the eight launch gates: what changed, how to deploy it, and what still blocks a real launch |
| [`docs/RELEASE_NOTES_v2.1.0.md`](docs/RELEASE_NOTES_v2.1.0.md) | You want the notes for the release that added database persistence, backpressure, and the graph cache: what changed, how to deploy it, and the 202/429 response semantics |
| [`docs/RELEASE_NOTES_v2.2.0.md`](docs/RELEASE_NOTES_v2.2.0.md) | You want the notes for the release that added the CI pipeline: what changed, the guard against false-green runs, the real dependency defect CI caught, and the branch-protection rules |
| [`scripts/check_docs_consistency.py`](scripts/check_docs_consistency.py) | You changed a document and want to prove it still agrees with the others |

---

## 13. Current status

### 13.1 Upgrade scope

V2.0 covers **24 upgrades** over the baseline, in four tiers: 5 blocking, 8 capability, 8 engineering quality, and 3 capability extension. Every item has an owner and a phase. The full list with evidence is in [`docs/PRD.md`](docs/PRD.md) §5.1.

### 13.2 Feature completeness

| Module | Status | Notes |
|---|---|---|
| Channel intake | Partial | Alibaba wired up; email and WhatsApp land in phase M2 |
| Extraction and retrieval | Partial | Model extraction is hardcoded; account tier and lead tier still conflated |
| Generation | Skeleton | Currently a hardcoded template; V2.0 wires in the target-language model |
| Guardrails | Mostly working | Twelve rules implemented and fail-closed; certification stripping coverage needs widening |
| Localization | Partial | Eight-step framework exists; term translation and time-of-day greeting do not yet take effect |
| Storage | Dual backend | `EVA_REPOSITORY` picks in-memory or Postgres; v2.1.0 wires the Postgres path end to end |
| Review console | Working | Queue and dashboard run; metrics still need to become real computations |
| Evaluation | Skeleton | The current gate scores with constants; V2.0 rebuilds it as a three-layer suite |
| Authorization | None | V2.0 adds the five-role permission model |

### 13.3 Known limitations

1. **Placeholder data**: every bundled row is fictional. Prices, certificate numbers, and certificate IDs are illustrative and must never be used for a real quotation.
2. **Automatic sending is off by default**: this is a design decision, not a defect.
3. **Evaluation scores are not a launch criterion**: synthetic and reverse-generated sets run optimistic against a real distribution. Reports carry that warning on the first screen.
4. **Multi-turn context covers one thread only**: cross-thread customer history is not aggregated yet.
5. **The read-only auditor role cannot see draft bodies**: this is intentional access control, not a bug.
6. **The code gates are closed, but this is still not a production service**: the v2.0.2 release fixed all eight launch gates (G-1~G-8) — every business endpoint is authenticated, webhook signatures are verified by default, the two concurrency races are closed, and the injection pattern table now covers 33 rules across ten languages. The v2.1.0 release added the three scale gates (G-9~G-11): the compiled graph is cached instead of rebuilt per message, storage can persist to Postgres, and a slow consumer now hits a bounded queue instead of growing it forever. The v2.2.0 release added the continuous-integration gate (G-12): every commit runs three checks — the documentation gate, the three-layer test suite against a real PostgreSQL, and coverage — and a branch rule keeps a failing run from being merged. The suite is green: 256 cases, 0 failures, 0 locked gaps. What still blocks a real launch is not code safety but missing inputs: eight decisions need real business data and credentials (see §14), and one engineering debt remains (the 241 MB language-detection dependency). The P-3 work added the startup-hygiene gate (G-13): `on_event` moved to `lifespan`, and sample preloading is now off by default. The D-20 fix also made all documented `EVA_*` environment variables take effect (G-14). The P-6 work added the dashboard-metrics gate (G-15): every metric now reports a target and an actual value, and metrics with no data source report null instead of a hard-coded string. The P-5 work added the confidence-decoupling gate (G-16): the confidence the router emits is no longer equal to the whitelist threshold, so that check can actually reject. The full report is in [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md); treat this code as a hardened skeleton, not a production service.

### 13.4 Out of scope

Lead sourcing, proactive outreach, automated follow-up sequences, standalone sites and per-language URLs, quote approval flows, contracts and payments, currency conversion, automatic prompt optimization.

---

## 14. Open items

Eight decisions still need input from outside this repository. Each one blocks a specific phase, and **no one — human or model — may fabricate these values**.

| ID | Item | Needed from | Blocks |
|---|---|---|---|
| Q-01 | Real, desensitized quote, certification, product, and glossary tables | Business | M0 data migration and all evaluation |
| Q-02 | At least three desensitized real inquiries across three languages | Business | The real-distribution segment of the evaluation suite |
| Q-03 | Written confirmation from at least three salespeople | Business lead | Phase 1 rollout |
| Q-04 | Channel credentials (Alibaba app key, mailbox IMAP, WhatsApp app secret) | IT | M2 channel integration |
| Q-05 | Model service choice and monthly budget ceiling | Decision owner | Technical selection and the resource budget |
| Q-06 | Alerting channel (WeCom or DingTalk webhook) | IT | FR-08 alerting |
| Q-07 | Certificate number formats and check-digit rules | Compliance | FR-03.7 stripping logic |
| Q-08 | Fields marked as unverified in the 24 market culture profiles | Business | M3 language enablement |

---

## 15. Contributing and verification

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

The documentation checker runs four layers: reference existence, semantic alignment, numeric consistency, and section-number uniqueness. It is the same gate used on this repository's own document set.

---

## 16. Languages

This README is the English master. Translations live in sibling files and stay in sync through the same consistency gate.

<p align="center">
  <a href="./README.md">English</a> ·
  <a href="./README.zh-CN.md">简体中文</a> ·
  <a href="./README.zh-TW.md">繁體中文</a> ·
  <a href="./README.fr.md">Français</a> ·
  <a href="./README.es.md">Español</a> ·
  <a href="./README.pt-BR.md">Português (BR)</a> ·
  <a href="./README.ar.md">العربية</a> ·
  <a href="./README.de.md">Deutsch</a>
</p>

---

## License

MIT for the code and documentation in this repository. Bundled placeholder data is synthetic and carries no real commercial value.
