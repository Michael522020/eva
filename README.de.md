# Eva · Mehrsprachiger Anfrage-Antwort-Agent

<p align="center">
  <b>Sprachen:</b>
  <a href="./README.md">Englisch</a> ·
  <a href="./README.zh-CN.md">Chinesisch (vereinfacht)</a> ·
  <a href="./README.zh-TW.md">Chinesisch (traditionell)</a> ·
  <a href="./README.fr.md">Französisch</a> ·
  <a href="./README.es.md">Spanisch</a> ·
  <a href="./README.pt-BR.md">Portugiesisch (BR)</a> ·
  <a href="./README.ar.md">Arabisch</a> ·
  <a href="./README.de.md">Deutsch</a>
</p>

> Ein Anfrage-Agent für exportorientierte Hersteller. Er nimmt rund um die Uhr eingehende Handelsanfragen auf, formuliert einen Entwurf in der Sprache des Einkäufers und **weigert sich, selbst etwas zu versenden, wenn eine Zahl oder ein Zertifikat falsch sein könnte.**
>
> **Repository-Status:** Der Code auf `main` ist das V1.0-Skelett. Der Upgrade-Plan auf V2.0 liegt in [`docs/PRD.md`](docs/PRD.md) und wird in [`docs/实施计划.md`](docs/实施计划.md) verfolgt. Siehe [Aktueller Stand](#13-current-status) für das, was heute tatsächlich funktioniert.

| | |
|---|---|
| Dokumentversion | v1.0 |
| Projektversion | Eva V2.0 (Upgrade geplant) |
| Basis-Commit | `7277a23` (2026-10-27) |
| Stack | Python 3.11 · FastAPI · LangGraph · Postgres + pgvector · Redis · Next.js |

---

## 1. Worum es geht

**In drei Sätzen**:

1. Er empfängt Handelsanfragen von Alibaba.com, per E-Mail und über WhatsApp, erkennt die Sprache des Einkäufers und ruft die passenden Produkt-, Angebots- und Zertifizierungsdatensätze ab.
2. Er formuliert einen Antwortentwurf in der Sprache des Einkäufers, und jeder Betrag in diesem Entwurf lässt sich auf eine konkrete Zeile der Angebotstabelle zurückführen.
3. Er führt zwölf Schutzregeln aus, bevor irgendetwas das Haus verlässt. **Ein Angebot, ein Neukunde oder ein einziger Treffer einer Schutzregel bedeutet: Ein Mensch prüft das — niemals ein automatischer Versand.**

### Fähigkeitentabelle

| Fähigkeit | Status | Anmerkungen |
|---|---|---|
| Mehrkanal-Eingang | Auf `main` nur Alibaba; V2.0 ergänzt E-Mail und WhatsApp, insgesamt drei Kanäle | Signaturprüfung, Idempotenz, Veraggregation der Threads |
| Spracherkennung | 13 geprüfte Sprachen, 24 Marktkulturprofile | `pt-BR` ist für Brasilien fest vorgegeben; spanische Auslösewörter sind in portugiesischen Ausgaben verboten |
| Angebotstransparenz | Jeder Betrag muss der zitierten Angebotszeile entsprechen | Ist sie nicht auffindbar, wird die Lücke erfasst — niemals geschätzt |
| Zertifizierungsprüfung | 12 Zertifizierungsfamilien, abgelaufene werden ausgeschlossen | Eine falsche Zertifizierungsaussage wird entfernt und eskaliert |
| Schutzregel-Gate | 12 Regeln, alle fail-closed | Eine Regel, die eine Ausnahme auslöst, gilt als Treffer |
| Lokalisierung | 8 deterministische Schritte, keine Modellaufrufe | Begriffe, Einheiten, Währung, Daten, Anrede, Begrüßung, Feiertage, Länge |
| Prüfkonsole | Ein Bildschirm mit allem, was zur Entscheidung nötig ist | Tastaturbedienung, Annahme per Klick, keine zweite Bestätigung |
| Feedback-Schleife | Manuelle Änderungen fließen in die Few-Shots zurück, stärker gewichtet als der Verlauf | 14 feste Ablehnungsgründe, Freitext nicht erlaubt |
| Evaluierungs-Gate | Testsuite mit 60 Fällen, zwei Gate-Ebenen | Synthetische Scores sind ausdrücklich kein Freigabekriterium |
| Kill-Switch | Global / Sprache / Land / Vertrieb | Neue Anfragen wechseln innerhalb von 30 Sekunden in die menschliche Prüfung |

---

## 2. Architektur

```mermaid
graph TB
    subgraph CH["Eingang"]
        AL[Alibaba.com]
        ML[Email IMAP]
        WA[WhatsApp]
        AD["Kanaladapter<br/>prüfen · normalisieren"]
    end
    subgraph GOV["Governance des Eingangs"]
        DEDUP["Idempotenz"]
        SPAM["Spam-Triage"]
        SESS["Thread-Aggregation"]
    end
    subgraph AGENT["Agentenkette · LangGraph, 11 Knoten"]
        direction LR
        N1[normalisieren] --> N2[intent] --> N3[stufe] --> N4[kunde] --> N5[abrufen]
        N5 --> N6[planen] --> N7[erzeugen] --> N8[lokalisieren] --> N9[prüfen] --> N10[weiterleiten] --> N11[persistieren]
    end
    subgraph DATA["Wissen und Regeln"]
        PG[("Postgres + pgvector<br/>Angebote · Zertifikate · Glossar · Kultur")]
        GL["12 Schutzregeln"]
        CP["Kulturprofile · 24 Märkte"]
    end
    subgraph OPS["Prüfung und Betrieb"]
        QC[Prüfwarteschlange]
        DASH[Dashboard]
        AUDIT[Audit-Protokoll]
        KS[Kill-Switch]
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
    KS -. wirksam .-> N10
```

**Schichtungsregeln**: Die Schutzregel-Ebene entscheidet nur, die Wissensebene liefert nur Fakten, die Erzeugungsebene formuliert nur Prosa, die Lokalisierungsebene wendet nur deterministische Transformationen an, die Routing-Ebene wählt nur eine Aktion. Vollständige Regeln in [`docs/CONTRACT.md`](docs/CONTRACT.md).

---

## 3. Kernablauf

### 3.1 Eine Anfrage von Ende zu Ende

```mermaid
flowchart TD
    A[Anfrage trifft ein] --> B{Signatur gültig?}
    B -- nein --> B1[Ablehnen und protokollieren]
    B -- ja --> C{Bereits verarbeitet?}
    C -- ja --> C1[Duplikatmarkierung zurückgeben]
    C -- nein --> D[Normalisieren]
    D --> E[Spam-Triage]
    E --> F{Stufe D?}
    F -- ja --> F1[Mit Trace archivieren]
    F -- nein --> G[Thread-Verlauf bündeln]
    G --> H[Intent und Lead-Stufe]
    H --> I[Kundenzuordnung und Sprachentscheidung]
    I --> J[Angebote, Zertifikate, Konditionen, Few-Shots abrufen]
    J --> K{Genau eine Angebotszeile?}
    K -- nein --> K1[Lücke erfassen, nicht schätzen]
    K -- ja --> L[Antwortpunkte und bis zu 2 Rückfragen planen]
    L --> M[In Zielsprache erzeugen]
    M --> N[In 8 Schritten lokalisieren]
    N --> O[Zwölf Schutzregeln, fail-closed]
    O --> P{Treffer?}
    P -- ja --> P1[Entfernen oder ablehnen]
    P -- nein --> Q[Weiterleiten]
    P1 --> Q
    Q --> R{Aktion}
    R -- automatischer Versand --> S[Im lokalen Zeitfenster des Kunden senden]
    R -- menschliche Prüfung --> T[Zur Prüfung einreihen]
    R -- eskalieren --> U[An Compliance übergeben]
    R -- ablehnen --> V[Archivieren]
    S --> W[Speichern und Audit schreiben]
    T --> W
    U --> W
    V --> W
```

### 3.2 Die acht Lokalisierungsschritte

```mermaid
flowchart LR
    L1[1 Begriffsfixierung] --> L2[2 Einheiten] --> L3[3 Währung] --> L4[4 Daten]
    L4 --> L5[5 Anrede] --> L6[6 Tageszeit] --> L7[7 Feiertage] --> L8[8 Länge]
    L8 --> T["localize_trace ausgeben<br/>sichtbar in der Prüfkonsole"]
```

Jeder Schritt wird in `localize_trace` protokolliert, sodass ein Prüfer genau sehen kann, welche Transformationen auf einen bestimmten Entwurf angewendet wurden.

---

## 4. Schlüsselsequenz

```mermaid
sequenceDiagram
    participant B as Einkäufer
    participant CH as Kanal
    participant API as API
    participant AG as Agent
    participant LLM as Modell
    participant GR as Schutzregeln
    participant DB as Postgres
    participant R as Vertriebsmitarbeiter
    participant UI as Prüfkonsole

    B->>CH: Anfrage (Deutsch, Modell + Menge + Lieferzeit)
    CH->>API: Webhook-Callback
    API->>API: Signatur und Idempotenz prüfen
    API->>AG: Einreihen
    AG->>DB: Thread-Kontext laden
    AG->>AG: Extrahieren, einstufen, Sprache entscheiden
    AG->>DB: Angebot und Zertifikate abrufen
    AG->>LLM: In Zielsprache erzeugen
    LLM-->>AG: Deutscher Entwurf
    AG->>AG: In 8 Schritten lokalisieren
    AG->>GR: Zwölf Schutzregeln
    GR-->>AG: Treffermenge
    AG->>AG: Weiterleiten (ein Angebot erzwingt die menschliche Prüfung)
    AG->>DB: Entscheidung und Schutzregel-Ereignisse speichern
    AG->>UI: Zur Prüfwarteschlange hinzufügen
    API-->>CH: Verpackte Antwort
    R->>UI: Warteschlange öffnen
    UI-->>R: Quelle, Entwurf, zitierte Zeile, Lücken, Schutzregeln, Trace
    R->>UI: Bearbeiten und annehmen
    UI->>DB: Feedback schreiben (Original, Endfassung, Diff, Grund)
    DB->>DB: Bearbeiteter Entwurf wird Few-Shot, stärker gewichtet als der Verlauf
```

---

## 5. Schnellstart

### 5.1 Voraussetzungen

Python 3.11 oder 3.12, [`uv`](https://docs.astral.sh/uv/), Node.js 20, Docker.

### 5.2 Ausführen

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

In einem zweiten Terminal:

```bash
cd apps/console
npm install
npm run dev
```

Öffnen Sie `http://127.0.0.1:3000/review`. Die Warteschlange enthält drei Platzhalter-Anfragen: eine deutsche E-Mail, eine englische Alibaba-Anfrage und eine WhatsApp-Nachricht auf brasilianischem Portugiesisch.

### 5.3 Smoke-Test

```bash
# one sample
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json

# push the same Alibaba payload twice; the second returns {"duplicate": true}
uv run python -m eva_core.agent.run --sample docs/inbound_samples/en_alibaba.json

# evaluation gate (V2.0)
uv run python -m eva_evals.run --gate
```

### 5.4 Bevor echte Daten verwendet werden

1. Legen Sie die echten `products.csv`, `quotes.csv`, `certifications.csv` und `glossary.csv` in `data/seeds/` ab — **nicht** in `_synthetic`.
2. Bereiten Sie mindestens drei anonymisierte echte Anfragen in `docs/inbound_samples/` vor.
3. Bestätigen Sie, dass mindestens drei Vertriebsmitarbeiter an der menschlichen Prüfung teilnehmen.
4. Arbeiten Sie die Freigabe-Checkliste in [`docs/实施计划.md`](docs/实施计划.md) §8 ab.

> **Platzhalter-Datenmodus**: Der automatische Versand ist im Code fest abgeschaltet, Lesevorgänge melden `[SYNTHETIC DATA]`, und Entwürfe können nur in die menschliche Prüfung gelangen. **Verwenden Sie das niemals für ein echtes Angebot.**

---

## 6. Verzeichnisstruktur und Datenmengen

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

**Datenmengen**: `data/` (Korpus, auf dem Host persistiert), Docker-Volumes (Postgres-Daten, Redis-Persistenz). Backup-Ziele und Wiederherstellungsverfahren: [`docs/PRD.md`](docs/PRD.md) §12.

---

## 7. Konfiguration

Die einzige Quelle der Wahrheit ist [`docs/PRD.md`](docs/PRD.md) §26. Die am häufigsten geänderten:

| Parameter | Standard | Bedeutung |
|---|---|---|
| `auto_send_enabled` | false | Hauptschalter für den automatischen Versand; im Platzhaltermodus fest abgeschaltet |
| `auto_send_min_confidence` | 0.85 | Unterhalb dieses Werts geht die Entscheidung an einen Menschen |
| `auto_send_whitelist_confidence` | 0.9 | Mindest-Confidence der Whitelist für den automatischen Versand |
| `verified_languages` | 13 Sprachen | Sprachen, die automatisch versendet werden dürfen |
| `prompt_version` | draft.j2@2026-12-02 | Versionskennzeichen des Prompts |
| `synthetic_data` | true | Platzhaltermodus; schaltet den automatischen Versand fest ab |
| `im_send_hour_start` / `end` | 8 / 20 | Versandfenster für Instant Messaging in der lokalen Zeit des Kunden |
| `guard_reject_max_retries` | 1 | Obergrenze für Neuerzeugungen nach einem Schutzregel-Treffer |
| `send_retry_max` | 3 | Anzahl der Sendewiederholungen |

### 7.1 Dienstports

| Dienst | Port |
|---|---|
| API | 8000 |
| Prüfkonsole | 3000 |
| Datenbank | 5432 |
| Cache | 6379 |

### 7.2 V2.0-Zielmetriken

| Metrik | Ziel |
|---|---|
| Erste Antwortzeit P50 | Unter 3 Minuten |
| Entwurfserstellung End-to-End | P95 unter 12 Sekunden |
| Entwurfserzeugung | P95 unter 8 Sekunden |
| Manuelle Änderungsquote | Unter 30 % |
| Falsch durchgelassene Schutzregel | 0 (harte Metrik, ein Vorkommen löst den Rollback aus) |
| Falsch blockierte Schutzregel | Unter 8 % |
| Fehlerrate der Spracherkennung | Unter 1 % |
| Präzision der Spam-Erkennung | Über 95 % |

---

## 8. Betriebshandbuch

### 8.1 Vertriebsmitarbeiter

| Ich möchte | Tun Sie das |
|---|---|
| Die heutigen Anfragen sehen | Prüfwarteschlange öffnen; Stufe A wird nach oben sortiert |
| Beurteilen, ob ein Entwurf verwendbar ist | Die drei Bereiche rechts lesen: welche Angebotszeile zitiert wurde, was fehlt, welche Regel ausgelöst hat |
| Einen Entwurf bearbeiten | An Ort und Stelle bearbeiten; der Ausgangstext links bleibt unverändert |
| Annehmen und senden | `A` drücken oder die Schaltfläche anklicken — **ein Klick sendet, kein Bestätigungsdialog** |
| Als Spam markieren | `X` drücken und einen der festen Ablehnungsgründe wählen |
| Zwischen Anfragen wechseln | `J` für die nächste, `K` für die vorherige |

### 8.2 Vertriebsleitung

| Ich möchte | Tun Sie das |
|---|---|
| Das Gesamtbild sehen | Dashboard; eine Metrik mit "Daten nicht verfügbar" bedeutet, dass die Erfassung fehlgeschlagen ist, nicht null |
| Herausfinden, wo eine Anfrage hängen bleibt | Von jeder Metrik aus in die Stichprobe drillen |
| Eine Regeländerung vorschlagen | Vorschlag einreichen; er durchläuft Prüfung und Versionssprung — Regeln werden nie live bearbeitet |

### 8.3 Compliance

| Ich möchte | Tun Sie das |
|---|---|
| Schutzregel-Treffer nachschlagen | Audit-Seite, filterbar nach Zeit, Regel und Anfrage |
| Einen Treffer nachverfolgen | Öffnen, um Entwurf, zitierte Datensätze und entfernte Sätze zu sehen |
| Sehen, was bereits gesendet wurde | Sendeprotokoll: Zeit, Empfänger, erfüllte Whitelist-Bedingungen, Confidence |
| Den automatischen Versand stoppen | Kill-Switch global, nach Sprache, Land oder Vertrieb umschalten |

### 8.4 Administration

| Ich möchte | Tun Sie das |
|---|---|
| Einen Kanal anbinden | Kanalbindungen; Zugangsdaten werden als Referenzen gespeichert und nie zurückgespiegelt |
| Not-Aus | Kill-Switch; neue Anfragen wechseln innerhalb von 30 Sekunden in die menschliche Prüfung |
| Einen Prompt zurückrollen | Die Prompt-Versionsliste unterstützt den Rücksprung auf jede historische Version |
| Die Evaluierung ausführen | Über die Administrationsseite anstoßen; ein Fehlschlag blockiert den Merge |

---

## 9. Fehlerbehebung

| Symptom | Wahrscheinliche Ursache | Maßnahme |
|---|---|---|
| Es kommen keine Anfragen an | Signaturfehler, falscher Idempotenz-Treffer oder abgelaufene Kanal-Zugangsdaten | Eingangsablehnungen auf der Audit-Seite prüfen; Kanalbindung verifizieren |
| Der Entwurf enthält keinen Preis | Keine Angebotszeile passte, oder mehr als eine passte | Lückenfeld lesen — **Preis niemals von Hand eintragen**; entweder die Angebotstabelle vervollständigen oder den Einkäufer fragen |
| Der Entwurf ist in der falschen Sprache | Fehlerhafte Spracherkennung | Localize-Trace lesen; übersteigt die Fehlerrate 1 %, Merkmalswörter ergänzen |
| Entwürfe kommen ständig zur Bearbeitung zurück | Prüfen Sie die drei häufigsten Ablehnungsgründe | Beheben Sie den häufigsten Grund — eine Regel oder einen Korpus-Eintrag — statt Funktionen hinzuzufügen |
| Alles landet in der menschlichen Prüfung | Whitelist zu streng oder der Kill-Switch ist aktiv | Schalterstatus prüfen und bestätigen, dass die Sprache in `verified_languages` steht |
| Alle Dashboard-Metriken zeigen null | Erfassungsfehler | Fehlende Metriken sind ausdrücklich gekennzeichnet; eine angezeigte 0 ist immer eine echte 0 |
| Alle Sendungen scheitern | Abgelaufene Zugangsdaten, Versandfenster nicht geöffnet oder ein Rückstand in der Dead-Letter-Queue | Dead-Letter-Tabelle prüfen; beachten Sie, dass Instant Messaging nur zwischen 08:00 und 20:00 Ortszeit sendet |
| Die Evaluierung wird plötzlich rot | Konflikt beim Korpus-Import oder eine Regeländerung | Prüfen, ob es sich um einen Assertion-Fehler oder einen Score-Einbruch handelt — **den Evaluierungssatz niemals bearbeiten, um ihn grün zu machen** |
| Nach einem Neustart sind Daten verschwunden | Es wird weiterhin das In-Memory-Repository verwendet | `EVA_REPOSITORY=postgres` setzen, damit in die Datenbank geschrieben wird; prüfen, ob die Migration angewendet wurde |

**Triage-Reihenfolge**: erst einordnen (Eingang / Erzeugung / Regeln / Routing / Speicherung), dann handeln. Raten über Schichten hinweg kostet Zeit.

---

## 10. Sicherheit und Berechtigungen

- Jeder Endpunkt verweigert standardmäßig; Berechtigungen werden nach Rolle vergeben (siehe [`docs/API.md`](docs/API.md) §1.3).
- Eingangs-Endpunkte authentifizieren sich über Kanalsignaturen; die schreibgeschützte Auditor-Rolle sieht weder Entwurftexte noch Kunden-PII, und der Feldsatz wird serverseitig gekürzt statt im Browser verborgen.
- Secrets werden ausschließlich aus Umgebungsvariablen injiziert — nie gespeichert, protokolliert oder in Fehlern ausgegeben.
- Kunden-E-Mails werden in Protokollen teilweise maskiert; Telefonnummern behalten nur die letzten vier Ziffern.
- Schutzregeln sind fail-closed: **jede Ausnahme einer Regel gilt als Treffer**, denn einmal zu viel zu blockieren ist billiger als einmal zu viel durchzulassen.
- Lässt sich der Status des Kill-Switch nicht lesen, gilt er als global aus. Eine nicht gesendete Nachricht ist besser als eine falsch gesendete.

---

## 11. Backup und Wiederherstellung

| Stufe | Daten | RTO | RPO | Verfahren |
|---|---|---|---|---|
| L1 kritisch | Angebote, Zertifizierungen, Regelversionen, Prompt-Versionen | 30 Minuten | 15 Minuten | Basis-Backup plus WAL-Archivierung |
| L2 wichtig | Anfragen, Entwürfe, Schutzregel-Ereignisse, Sendeprotokoll | 2 Stunden | 1 Stunde | Tägliches Vollbackup plus WAL |
| L3 normal | Feedback, Few-Shot-Pool, Evaluierungsprotokolle | 8 Stunden | 24 Stunden | Tägliches Vollbackup |

> **Kopieren Sie das Datenbankverzeichnis nicht als Backup.** WAL- und Shared-Buffer-Zustand wären inkonsistent und die Wiederherstellung still beschädigt. Nutzen Sie die Backup-Werkzeuge der Datenbank selbst und prüfen Sie nach jeder Wiederherstellung Zeilenzahlen und Zitierkonsistenz.

---

## 12. Dokumentationsübersicht

| Dokument | Wann Sie es lesen sollten |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | Sie wissen wollen, warum es das gibt, was es tut, wo es im Wettbewerb einzuordnen ist und wie es abgenommen wird |
| [`docs/实施计划.md`](docs/实施计划.md) | Sie wissen wollen, was zuerst gebaut wird, welche Abhängigkeiten bestehen, wie jedes Gate bestanden wird und wie die Freigabe-Checkliste aussieht |
| [`docs/API.md`](docs/API.md) | Sie gegen den Dienst integrieren oder die Fehlercodes und Berechtigungspunkte benötigen |
| [`docs/CONTRACT.md`](docs/CONTRACT.md) | **Bevor Sie Code schreiben** — Abhängigkeitsregeln, Invarianten, Testanforderungen, Prüfcheckliste |
| [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | Sie wollen den vollständigen Testbericht: Umfang, Methode, 256 Fälle, Last-Ergebnisse, die 20 Defekte und die Freigabe-Gates |
| [`docs/RELEASE_NOTES_v2.0.2.md`](docs/RELEASE_NOTES_v2.0.2.md) | Sie wollen die Notes des Releases, das die acht Gates geschlossen hat: was sich geändert hat, wie Sie es deployen und was einen echten Start weiterhin blockiert |
| [`docs/RELEASE_NOTES_v2.1.0.md`](docs/RELEASE_NOTES_v2.1.0.md) | Sie wollen die Notes zur Version mit Datenbank-Persistenz, Rückstau-Kontrolle und Graph-Cache: was sich geändert hat, wie Sie deployen und die 202/429-Semantik |
| [`docs/RELEASE_NOTES_v2.2.0.md`](docs/RELEASE_NOTES_v2.2.0.md) | Sie wollen die Notes zur Version mit der Continuous-Integration-Pipeline: was sich geändert hat, die Wache gegen falsches Grün, der echte Abhängigkeitsfehler, den die CI gefunden hat, und die Branch-Schutzregeln |
| [`scripts/check_docs_consistency.py`](scripts/check_docs_consistency.py) | Sie ein Dokument geändert haben und belegen wollen, dass es weiterhin mit den übrigen übereinstimmt |

---

## 13. Aktueller Stand

### 13.1 Umfang des Upgrades

V2.0 umfasst **24 Upgrades** gegenüber dem Ausgangsstand, verteilt auf vier Stufen: 5 blockierend, 8 Funktionsausbau, 8 Engineering-Qualität und 3 Erweiterungsfunktionen. Jeder Punkt hat einen Verantwortlichen und eine Phase. Die vollständige Liste mit Belegen steht in [`docs/PRD.md`](docs/PRD.md) §5.1.

### 13.2 Funktionsvollständigkeit

| Modul | Status | Anmerkungen |
|---|---|---|
| Kanaleingang | Teilweise | Alibaba angebunden; E-Mail und WhatsApp kommen in Phase M2 |
| Extraktion und Abruf | Teilweise | Die Modell-Extraktion ist fest verdrahtet; Kontostufe und Lead-Stufe sind noch vermischt |
| Generierung | Skelett | Derzeit eine feste Vorlage; V2.0 bindet das Modell der Zielsprache ein |
| Schutzregeln | Überwiegend funktionsfähig | Zwölf Regeln implementiert und fail-closed; die Abdeckung beim Entfernen von Zertifizierungen muss erweitert werden |
| Lokalisierung | Teilweise | Ein Acht-Schritte-Rahmen existiert; Begriffsübersetzung und Tageszeit-Begrüßung wirken noch nicht |
| Speicher | Zwei Backends | `EVA_REPOSITORY` wählt Arbeitsspeicher oder Postgres; v2.1.0 verdrahtet den Postgres-Pfad durchgängig |
| Prüfkonsole | Funktioniert | Warteschlange und Dashboard laufen; die Metriken müssen noch zu echten Berechnungen werden |
| Evaluierung | Skelett | Das aktuelle Gate bewertet mit Konstanten; V2.0 baut es als dreistufige Suite neu auf |
| Berechtigungen | Keine | V2.0 führt das Berechtigungsmodell mit fünf Rollen ein |

### 13.3 Bekannte Einschränkungen

1. **Platzhalterdaten**: jede mitgelieferte Zeile ist fiktiv. Preise, Zertifikatsnummern und Zertifikats-IDs sind exemplarisch und dürfen niemals für ein echtes Angebot verwendet werden.
2. **Der automatische Versand ist standardmäßig aus**: das ist eine Designentscheidung, kein Fehler.
3. **Evaluierungs-Scores sind kein Freigabekriterium**: synthetische und rückwärts generierte Datensätze laufen gegenüber einer echten Verteilung zu optimistisch. Die Berichte tragen diesen Hinweis auf der ersten Seite.
4. **Der Mehrdialog-Kontext umfasst nur einen Thread**: kundenhistorienübergreifende Verläufe werden noch nicht aggregiert.
5. **Die schreibgeschützte Auditor-Rolle sieht keine Entwurftexte**: das ist eine bewusste Zugriffskontrolle, kein Fehler.
6. **Die Code-Gates sind geschlossen, aber das ist weiterhin kein Produktionsdienst**: Release v2.0.2 hat alle acht Freigabe-Gates (G-1~G-8) behoben — jeder Geschäfts-Endpunkt ist authentifiziert, die Webhook-Signaturprüfung ist standardmäßig aktiv, die beiden Nebenläufigkeits-Rennen sind geschlossen, und die Injektions-Mustertabelle deckt nun 33 Regeln in zehn Sprachen ab. Release v2.1.0 hat die drei Skalierungs-Gates ergänzt (G-9~G-11): der übersetzte Graph wird zwischengespeichert statt pro Nachricht neu gebaut, die Persistenz kann nach Postgres schreiben, und ein langsamer Verbraucher stößt auf eine begrenzte Warteschlange, statt sie endlos wachsen zu lassen. Release v2.2.0 hat das Continuous-Integration-Gate ergänzt (G-12): jeder Commit durchläuft drei Prüfungen — das Dokumentations-Gate, die dreischichtige Testsuite gegen ein echtes PostgreSQL und die Abdeckung — und eine Branch-Regel verhindert, dass ein fehlgeschlagener Lauf gemergt wird. Die Suite ist grün: 256 Fälle, 0 Fehlschläge, 0 gesperrte Lücken. Was einen echten Start noch blockiert, ist nicht die Codesicherheit, sondern die fehlenden Eingaben: acht Entscheidungen benötigen echte Geschäftsdaten und Zugangsdaten (siehe §14), und eine technische Schuld bleibt (die 241 MB schwere Spracherkennungs-Abhängigkeit). Die P-3-Arbeit hat das Start-Hygiene-Gate ergänzt (G-13): `on_event` wurde auf `lifespan` migriert, und das Vorladen von Beispielen ist jetzt standardmäßig deaktiviert. Die D-20-Korrektur hat außerdem alle dokumentierten `EVA_*` Umgebungsvariablen wirksam gemacht (G-14). Die P-6-Arbeit hat das Dashboard-Kennzahlen-Gate ergänzt (G-15): Jede Kennzahl meldet jetzt einen Zielwert und einen Messwert, und Kennzahlen ohne Datenquelle geben null zurück statt einer fest verdrahteten Zeichenkette. Die P-5-Arbeit hat das Konfidenz-Entkopplungs-Gate ergänzt (G-16): Die vom Router ausgegebene Konfidenz ist nicht mehr gleich dem Whitelist-Schwellenwert, sodass diese Prüfung tatsächlich ablehnen kann. Der vollständige Bericht steht in [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md); behandeln Sie diesen Code als gehärtetes Gerüst, nicht als Produktionsdienst.

### 13.4 Nicht im Umfang

Lead-Recherche, proaktive Ansprache, automatisierte Nachfass-Sequenzen, eigenständige Websites und URLs je Sprache, Angebotsfreigabe-Abläufe, Verträge und Zahlungen, Währungsumrechnung, automatische Prompt-Optimierung.

---

## 14. Offene Punkte

Acht Entscheidungen benötigen weiterhin Eingaben von außerhalb dieses Repositorys. Jede blockiert eine bestimmte Phase, und **niemand — weder Mensch noch Modell — darf diese Werte erfinden**.

| ID | Punkt | Benötigt von | Blockiert |
|---|---|---|---|
| Q-01 | Echte, anonymisierte Angebots-, Zertifizierungs-, Produkt- und Glossartabellen | Business | M0-Datenmigration und die gesamte Evaluierung |
| Q-02 | Mindestens drei anonymisierte echte Anfragen in drei Sprachen | Business | Das Segment der realen Verteilung in der Evaluierungssuite |
| Q-03 | Schriftliche Bestätigung von mindestens drei Vertriebsmitarbeitern | Vertriebsleitung | Rollout von Phase 1 |
| Q-04 | Kanal-Zugangsdaten (Alibaba App Key, Postfach-IMAP, WhatsApp App Secret) | IT | Kanalintegration in M2 |
| Q-05 | Wahl des Modelldienstes und monatliche Budgetobergrenze | Entscheidungsverantwortlicher | Technische Auswahl und Ressourcenbudget |
| Q-06 | Alarmierungskanal (WeCom- oder DingTalk-Webhook) | IT | FR-08-Alarmierung |
| Q-07 | Formate der Zertifikatsnummern und Prüfzifferregeln | Compliance | Entfernungslogik in FR-03.7 |
| Q-08 | In den 24 Marktkulturprofilen als unverifiziert markierte Felder | Business | Sprachfreischaltung in M3 |

---

## 15. Mitwirken und Prüfen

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

Der Dokumentationsprüfer läuft in vier Schichten: Existenz der Verweise, semantische Übereinstimmung, numerische Konsistenz und Eindeutigkeit der Abschnittsnummern. Es ist dieselbe Schranke, die auch für den eigenen Dokumentensatz dieses Repositorys verwendet wird.

---

## 16. Sprachen

Dieses README ist die englische Fassung. Übersetzungen liegen in gleichnamigen Dateien nebenan und werden durch dieselbe Konsistenzschranke synchron gehalten.

<p align="center">
  <a href="./README.md">Englisch</a> ·
  <a href="./README.zh-CN.md">Chinesisch (vereinfacht)</a> ·
  <a href="./README.zh-TW.md">Chinesisch (traditionell)</a> ·
  <a href="./README.fr.md">Französisch</a> ·
  <a href="./README.es.md">Spanisch</a> ·
  <a href="./README.pt-BR.md">Portugiesisch (BR)</a> ·
  <a href="./README.ar.md">Arabisch</a> ·
  <a href="./README.de.md">Deutsch</a>
</p>

---

## Lizenz

MIT für den Code und die Dokumentation in diesem Repository. Die mitgelieferten Platzhalterdaten sind synthetisch und tragen keinen realen Geschäftswert.
