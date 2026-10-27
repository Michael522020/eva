# Eva · 多语种询盘应答 Agent

<p><strong style="color:#b00020">简体中文：</strong>当前数据是占位数据，放在 <code>data/seeds/_synthetic/</code>。价格、认证、证书号都是虚构的。读取时会打出 <code>[SYNTHETIC DATA]</code>。自动发送被强制关闭，草稿只能进人审。不能用于真实报价。</p>
<p><strong style="color:#b00020">繁體中文：</strong>目前資料是占位資料，放在 <code>data/seeds/_synthetic/</code>。價格、認證、證書號都是虛構的。讀取時會輸出 <code>[SYNTHETIC DATA]</code>。自動發送被強制關閉，草稿只能進人工審核。不能用於真實報價。</p>
<p><strong style="color:#b00020">English:</strong> The bundled tables are synthetic and live in <code>data/seeds/_synthetic/</code>. Prices, certificates, and certificate numbers are fictional. Readers log <code>[SYNTHETIC DATA]</code>. Auto-send is forced off. Drafts can only enter human review. Do not use them for a real quotation.</p>
<p><strong style="color:#b00020">Français :</strong> Les tables fournies sont fictives, dans <code>data/seeds/_synthetic/</code>. Les prix et les numéros de certificat sont inventés pour l’essai. L’envoi automatique est bloqué. Les brouillons vont uniquement en relecture humaine.</p>
<p><strong style="color:#b00020">Español:</strong> Las tablas incluidas son ficticias y están en <code>data/seeds/_synthetic/</code>. Los precios y los números de certificado no son reales. El envío automático está apagado. Los borradores solo pasan a revisión humana.</p>
<p><strong style="color:#b00020">Português:</strong> As tabelas incluídas são fictícias e ficam em <code>data/seeds/_synthetic/</code>. Preços e números de certificado não são reais. O envio automático está desligado. Os rascunhos só seguem para revisão humana.</p>
<div dir="rtl"><p><strong style="color:#b00020">العربية:</strong> الجداول المرفقة تجريبية وتقع في <code>data/seeds/_synthetic/</code>. الأسعار وأرقام الشهادات غير حقيقية. الإرسال التلقائي مغلق. المسودات تذهب فقط إلى المراجعة البشرية.</p></div>
<p><strong style="color:#b00020">Deutsch:</strong> Die mitgelieferten Tabellen sind Platzhalter unter <code>data/seeds/_synthetic/</code>. Preise und Zertifikatsnummern sind erfunden. Automatisches Senden ist aus. Entwürfe gehen nur in die menschliche Prüfung.</p>

[简体中文](#简体中文) · [繁體中文](#繁體中文) · [English](#english) · [Français](#français) · [Español](#español) · [Português](#português) · [العربية](#العربية) · [Deutsch](#deutsch)

---

## 简体中文

Eva 接收阿里国际站、邮件和 WhatsApp 询盘，识别语言，检索占位产品、报价和认证，用目标语言写回复草稿，再经过 12 条红线校验。含报价、新客户或任何红线命中都不会自动发出。

### 十分钟跑起来

需要 Python 3.11 或 3.12、[uv](https://docs.astral.sh/uv/)、Node.js 20、Docker。

```bash
docker compose up -d
copy .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

另开一个终端：

```bash
cd apps/console
npm install
npm run dev
```

浏览器打开 `http://127.0.0.1:3000/review`。队列里是三条占位询盘：德语邮件、英语阿里国际站、巴西葡语 WhatsApp。

单条样本：

```bash
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json
```

重复推送同一条阿里询盘时，第二次返回 `{"duplicate": true}`。

如果 PyPI 下载中断，可以改用镜像：`uv sync --default-index https://pypi.tuna.tsinghua.edu.cn/simple`。

### 架构

```mermaid
flowchart LR
  webhook[渠道适配器] --> dedupe[去重与反垃圾]
  dedupe --> lang[语言与客户]
  lang --> kb[报价与认证检索]
  kb --> draft[目标语言草稿]
  draft --> guard[十二条红线]
  guard --> route[人审 / 升级 / 拒绝]
```

状态机节点：`normalize → classify_intent → score_lead → match_customer → retrieve → plan → draft → localize → guard → route → persist`。

本地化八步都不调用模型：术语锁定、单位、币种不换算、日期、称呼、问候、假日、长度。报价币种只来自报价行。

### 换成真实数据之前

把真实的 `products.csv`、`quotes.csv`、`certifications.csv`、`glossary.csv` 放到 `data/seeds/`，不要放进 `_synthetic`。准备至少三条脱敏真实询盘。确认有业务员参与人审。评测集里的合成夹具不能当上线依据，见 `docs/judge_calibration.md` 和 `docs/rollout_plan.md`。

提示词原文在 `docs/prompt_kit.md`、`P1_core_agent.md`、`P2_multilingual.md`、`P3_hitl_evals.md`。

---

## 繁體中文

Eva 接收阿里國際站、郵件和 WhatsApp 詢盤，辨識語言，檢索占位產品、報價和認證，用目標語言寫回覆草稿，再經過 12 條紅線檢查。含報價、新客戶或任何紅線命中都不會自動送出。

### 十分鐘跑起來

需要 Python 3.11 或 3.12、uv、Node.js 20、Docker。

```bash
docker compose up -d
copy .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

另一個終端機：

```bash
cd apps/console
npm install
npm run dev
```

打開 `http://127.0.0.1:3000/review`。隊列裡是三條占位詢盤：德文郵件、英文阿里國際站、巴西葡萄牙文 WhatsApp。

```bash
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json
```

同一條阿里詢盤推送兩次時，第二次回傳 `{"duplicate": true}`。

正式使用前，請把真實四張表放到 `data/seeds/`，並準備脫敏後的真實詢盤。占位評測不能作為上線依據。

---

## English

Eva accepts Alibaba, email, and WhatsApp inquiries, detects the language, looks up the placeholder product, quote, and certificate rows, writes a draft in the target language, and runs twelve guard rules. A quote, a new customer, or any guard hit cannot be auto-sent.

### Run it in about ten minutes

You need Python 3.11 or 3.12, uv, Node.js 20, and Docker.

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

Open `http://127.0.0.1:3000/review`. The queue contains three placeholder inquiries: a German email, an English Alibaba inquiry, and a Brazilian Portuguese WhatsApp message.

```bash
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json
```

Posting the same Alibaba payload twice returns `{"duplicate": true}` the second time.

```mermaid
flowchart LR
  webhook[Channel adapter] --> dedupe[Dedupe and spam]
  dedupe --> lang[Language and customer]
  lang --> kb[Quote and certificate lookup]
  kb --> draft[Draft in the target language]
  draft --> guard[Twelve guard rules]
  guard --> route[Review, escalate, or reject]
```

Before real use, put the real four CSV files in `data/seeds/` and add desensitized real inquiries. The synthetic eval fixtures are not a launch gate. See `docs/judge_calibration.md` and `docs/rollout_plan.md`.

---

## Français

Eva reçoit les demandes Alibaba, e-mail et WhatsApp, détecte la langue, retrouve les lignes fictives de produit, de prix et de certificat, rédige un brouillon dans la langue cible, puis applique douze règles de contrôle. Un prix, un nouveau client ou une alerte ne part jamais automatiquement.

### Démarrage

Python 3.11 ou 3.12, uv, Node.js 20 et Docker.

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

Puis :

```bash
cd apps/console
npm install
npm run dev
```

Ouvrez `http://127.0.0.1:3000/review`. La file contient un e-mail allemand, une demande Alibaba en anglais et un WhatsApp en portugais du Brésil.

```bash
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json
```

Le second envoi du même message Alibaba renvoie `{"duplicate": true}`. Avant un usage réel, placez les quatre CSV réels dans `data/seeds/`.

---

## Español

Eva recibe consultas de Alibaba, correo y WhatsApp, detecta el idioma, busca las filas ficticias de producto, precio y certificado, redacta en el idioma de destino y aplica doce reglas de control. Un precio, un cliente nuevo o cualquier alerta no se envía solo.

### Puesta en marcha

Python 3.11 o 3.12, uv, Node.js 20 y Docker.

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

Después:

```bash
cd apps/console
npm install
npm run dev
```

Abra `http://127.0.0.1:3000/review`. Hay tres consultas de prueba: correo en alemán, Alibaba en inglés y WhatsApp en portugués de Brasil.

```bash
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json
```

El segundo envío del mismo mensaje devuelve `{"duplicate": true}`. Antes del uso real, ponga los cuatro CSV reales en `data/seeds/`.

---

## Português

A Eva recebe consultas da Alibaba, e-mail e WhatsApp, detecta o idioma, busca as linhas fictícias de produto, preço e certificado, escreve o rascunho no idioma de destino e aplica doze regras de controle. Preço, cliente novo ou qualquer alerta não é enviado sozinho.

### Como subir

Python 3.11 ou 3.12, uv, Node.js 20 e Docker.

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

Depois:

```bash
cd apps/console
npm install
npm run dev
```

Abra `http://127.0.0.1:3000/review`. A fila tem três consultas de teste: e-mail em alemão, Alibaba em inglês e WhatsApp em português do Brasil.

```bash
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json
```

O segundo envio da mesma mensagem devolve `{"duplicate": true}`. Antes do uso real, coloque os quatro CSV reais em `data/seeds/`.

---

## العربية

<div dir="rtl">

إيفا تستقبل استفسارات علي بابا والبريد وواتساب، وتتعرف على اللغة، وتبحث في صفوف تجريبية للمنتج والسعر والشهادة، ثم تكتب مسودة بلغة العميل وتمررها على اثنتي عشرة قاعدة. أي سعر أو عميل جديد أو تنبيه لا يُرسل تلقائيا.

### التشغيل

يلزم Python 3.11 أو 3.12 و uv و Node.js 20 و Docker.

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

ثم:

```bash
cd apps/console
npm install
npm run dev
```

افتح `http://127.0.0.1:3000/review`. الطابور فيه ثلاث رسائل تجريبية: بريد ألماني، واستفسار علي بابا بالإنجليزية، وواتساب بالبرتغالية البرازيلية.

```bash
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json
```

الإرسال الثاني لنفس الرسالة يعيد `{"duplicate": true}`. قبل الاستخدام الحقيقي ضع ملفات CSV الأربعة الحقيقية في `data/seeds/`.

</div>

---

## Deutsch

Eva nimmt Alibaba-, E-Mail- und WhatsApp-Anfragen an, erkennt die Sprache, sucht die Platzhalterzeilen für Produkt, Preis und Zertifikat, schreibt den Entwurf in der Zielsprache und prüft zwölf Regeln. Ein Preis, ein Neukunde oder ein Treffer geht nicht automatisch hinaus.

### Start

Python 3.11 oder 3.12, uv, Node.js 20 und Docker.

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

Danach:

```bash
cd apps/console
npm install
npm run dev
```

Öffnen Sie `http://127.0.0.1:3000/review`. In der Warteschlange liegen drei Platzhalter: eine deutsche E-Mail, eine englische Alibaba-Anfrage und eine brasilianische WhatsApp-Nachricht.

```bash
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json
```

Dieselbe Alibaba-Nachricht ein zweites Mal liefert `{"duplicate": true}`. Vor dem echten Einsatz gehören die vier echten CSV-Dateien nach `data/seeds/`.
