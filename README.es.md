# Eva · Agente multilingüe de respuesta a consultas

<p align="center">
  <b>Idiomas:</b>
  <a href="./README.md">Inglés</a> ·
  <a href="./README.zh-CN.md">Chino simplificado</a> ·
  <a href="./README.zh-TW.md">Chino tradicional</a> ·
  <a href="./README.fr.md">Francés</a> ·
  <a href="./README.es.md">Español</a> ·
  <a href="./README.pt-BR.md">Portugués (BR)</a> ·
  <a href="./README.ar.md">Árabe</a> ·
  <a href="./README.de.md">Alemán</a>
</p>

> Un agente de gestión de consultas para fabricantes orientados a la exportación. Atiende consultas comerciales entrantes las 24 horas, redacta una respuesta en el idioma del comprador y **se niega a enviar nada por su cuenta cuando una cifra o un certificado podría ser incorrecto.**
>
> **Estado del repositorio:** el código en `main` es el esqueleto de V1.0. El plan de actualización a V2.0 vive en [`docs/PRD.md`](docs/PRD.md) y se sigue en [`docs/实施计划.md`](docs/实施计划.md). Consulta [Estado actual](#13-current-status) para saber qué funciona hoy realmente.

| | |
|---|---|
| Versión del documento | v1.0 |
| Versión del proyecto | Eva V2.0 (actualización prevista) |
| Commit base | `7277a23` (2026-10-27) |
| Pila tecnológica | Python 3.11 · FastAPI · LangGraph · Postgres + pgvector · Redis · Next.js |

---

## 1. De qué trata

**En tres frases:**

1. Recibe consultas comerciales de Alibaba.com, del correo electrónico y de WhatsApp, detecta el idioma del comprador y busca los registros de producto, cotización y certificación correspondientes.
2. Redacta un borrador de respuesta en el idioma del comprador, y cada importe de ese borrador se remite a una fila concreta de la tabla de cotizaciones.
3. Ejecuta doce reglas de barrera de seguridad antes de que nada pueda salir. **Una cotización, un cliente nuevo o el disparo de una sola barrera de seguridad exigen una revisión humana, nunca un envío automático.**

### Tabla de capacidades

| Capacidad | Estado | Notas |
|---|---|---|
| Captación multicanal | Solo Alibaba en `main`; V2.0 añade el correo electrónico y WhatsApp, para tres canales en total | Verificación de firma, idempotencia, agrupación de hilos |
| Detección de idioma | 13 idiomas verificados, 24 perfiles culturales de mercado | `pt-BR` se impone para Brasil; las palabras disparadoras en español están prohibidas en la salida en portugués |
| Trazabilidad de cotizaciones | Cada importe debe ser igual a la fila de cotización citada | Si no se encuentra, el hueco queda registrado, nunca estimado |
| Verificación de certificaciones | 12 familias de certificaciones, se excluyen las caducadas | Una declaración de certificación falsa se elimina y se escala |
| Barrera de seguridad | 12 reglas, todas fail-closed | Una regla que lanza un error se trata como un disparo |
| Localización | 8 pasos deterministas, sin llamadas al modelo | Términos, unidades, moneda, fechas, tratamiento, saludo, festivos, longitud |
| Consola de revisión | Una pantalla con todo lo necesario para decidir | Control por teclado, aceptación en un clic, sin segunda confirmación |
| Bucle de retroalimentación | Las ediciones humanas vuelven al few-shot, con más peso que el histórico | 14 motivos de rechazo fijos, sin texto libre |
| Control de evaluación | Suite de 60 casos, dos capas de control | Las puntuaciones sintéticas no son explícitamente un criterio de lanzamiento |
| Interruptor de emergencia | Global / idioma / país / comercial | Las consultas nuevas pasan a revisión humana en menos de 30 segundos |

---

## 2. Arquitectura

```mermaid
graph TB
    subgraph CH["Ingesta"]
        AL[Alibaba.com]
        ML[Correo IMAP]
        WA[WhatsApp]
        AD["Adaptador de canal<br/>verificar · normalizar"]
    end
    subgraph GOV["Gobernanza de la ingesta"]
        DEDUP["Idempotencia"]
        SPAM["Clasificación de spam"]
        SESS["Agrupación de hilos"]
    end
    subgraph AGENT["Cadena de agente · LangGraph, 11 nodos"]
        direction LR
        N1[normalizar] --> N2[intención] --> N3[nivel] --> N4[cliente] --> N5[recuperar]
        N5 --> N6[planificar] --> N7[generar] --> N8[localizar] --> N9[barrera] --> N10[enrutar] --> N11[persistir]
    end
    subgraph DATA["Conocimiento y reglas"]
        PG[("Postgres + pgvector<br/>cotizaciones · certificados · glosario · culturas")]
        GL["12 reglas de barrera de seguridad"]
        CP["Perfiles culturales · 24 mercados"]
    end
    subgraph OPS["Revisión y operaciones"]
        QC[Cola de revisión]
        DASH[Panel de control]
        AUDIT[Registro de auditoría]
        KS[Interruptor de emergencia]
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
    KS -. activo .-> N10
```

**Reglas de capas**: la capa de seguridad solo decide, la capa de conocimiento solo produce hechos, la capa de generación solo redacta prosa, la capa de localización solo aplica transformaciones deterministas y la capa de enrutado solo elige una acción. Reglas completas en [`docs/CONTRACT.md`](docs/CONTRACT.md).

---

## 3. Flujo principal

### 3.1 Una consulta, de principio a fin

```mermaid
flowchart TD
    A[Llega la consulta] --> B{Firma válida?}
    B -- no --> B1[Rechazar y auditar]
    B -- sí --> C{Ya procesada?}
    C -- sí --> C1[Devolver marca de duplicado]
    C -- no --> D[Normalizar]
    D --> E[Clasificación de spam]
    E --> F{Nivel D?}
    F -- sí --> F1[Archivar con traza]
    F -- no --> G[Agregar historial del hilo]
    G --> H[Intención y nivel de prospecto]
    H --> I[Coincidencia de cliente y decisión de idioma]
    I --> J[Recuperar cotizaciones, certificados, términos, few-shot]
    J --> K{Exactamente una fila de cotización?}
    K -- no --> K1[Registrar el hueco, no estimar]
    K -- sí --> L[Planificar puntos de respuesta y hasta 2 preguntas]
    L --> M[Generar en el idioma objetivo]
    M --> N[Localizar en 8 pasos]
    N --> O[Doce barreras de seguridad, fail-closed]
    O --> P{Hay disparo?}
    P -- sí --> P1[Eliminar o rechazar]
    P -- no --> Q[Enrutar]
    P1 --> Q
    Q --> R{Acción}
    R -- envío automático --> S[Enviar dentro de la franja local del cliente]
    R -- revisión humana --> T[Encolar para revisión]
    R -- escalar --> U[Entregar a cumplimiento]
    R -- rechazar --> V[Archivar]
    S --> W[Persistir y escribir la auditoría]
    T --> W
    U --> W
    V --> W
```

### 3.2 Los ocho pasos de localización

```mermaid
flowchart LR
    L1[1 bloqueo de términos] --> L2[2 unidades] --> L3[3 moneda] --> L4[4 fechas]
    L4 --> L5[5 tratamiento] --> L6[6 momento del día] --> L7[7 festivos] --> L8[8 longitud]
    L8 --> T["emitir localize_trace<br/>visible en la consola de revisión"]
```

Cada paso se escribe en `localize_trace`, de modo que un revisor puede ver exactamente qué transformaciones se aplicaron a un borrador concreto.

---

## 4. Secuencia clave

```mermaid
sequenceDiagram
    participant B as Comprador
    participant CH as Canal
    participant API as API
    participant AG as Agente
    participant LLM as Modelo
    participant GR as Barreras
    participant DB as Postgres
    participant R as Comercial
    participant UI as Consola de revisión

    B->>CH: Consulta (alemán, modelo + cantidad + plazo)
    CH->>API: Callback de webhook
    API->>API: Verificar firma e idempotencia
    API->>AG: Encolar
    AG->>DB: Cargar el contexto del hilo
    AG->>AG: Extraer, clasificar, decidir el idioma
    AG->>DB: Recuperar cotización y certificados
    AG->>LLM: Generar en el idioma objetivo
    LLM-->>AG: Borrador en alemán
    AG->>AG: Localizar en 8 pasos
    AG->>GR: Doce barreras de seguridad
    GR-->>AG: Conjunto de disparos
    AG->>AG: Enrutar (una cotización obliga a revisión humana)
    AG->>DB: Persistir la decisión y los eventos de barrera
    AG->>UI: Añadir a la cola de revisión
    API-->>CH: Respuesta envuelta
    R->>UI: Abrir la cola
    UI-->>R: Origen, borrador, fila citada, huecos, barreras, traza
    R->>UI: Editar y aceptar
    UI->>DB: Escribir la retroalimentación (original, final, diff, motivo)
    DB->>DB: El borrador editado entra al few-shot, con más peso que el histórico
```

---

## 5. Inicio rápido

### 5.1 Requisitos

Python 3.11 o 3.12, [`uv`](https://docs.astral.sh/uv/), Node.js 20, Docker.

### 5.2 Cómo ejecutarlo

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

En una segunda terminal:

```bash
cd apps/console
npm install
npm run dev
```

Abre `http://127.0.0.1:3000/review`. La cola contiene tres consultas de ejemplo: un correo en alemán, una consulta de Alibaba en inglés y un mensaje de WhatsApp en portugués de Brasil.

### 5.3 Prueba de humo

```bash
# one sample
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json

# push the same Alibaba payload twice; the second returns {"duplicate": true}
uv run python -m eva_core.agent.run --sample docs/inbound_samples/en_alibaba.json

# evaluation gate (V2.0)
uv run python -m eva_evals.run --gate
```

### 5.4 Antes de usar datos reales

1. Coloca los `products.csv`, `quotes.csv`, `certifications.csv` y `glossary.csv` reales en `data/seeds/`, **no** en `_synthetic`.
2. Prepara al menos tres consultas reales desensibilizadas en `docs/inbound_samples/`.
3. Confirma que al menos tres comercialesカスタ en la revisión humana.
4. Repasa la lista de comprobación de lanzamiento en [`docs/实施计划.md`](docs/实施计划.md) §8.

> **Modo de datos de ejemplo**: el envío automático queda forzado a apagado en el código, las lecturas registran `[SYNTHETIC DATA]` y los borradores solo pueden entrar en revisión humana. **Nunca lo uses para una cotización real.**

---

## 6. Estructura de directorios y volúmenes de datos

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

**Volúmenes de datos**: `data/` (corpus, persistido en el host), volúmenes Docker (datos de Postgres, persistencia de Redis). Objetivos de respaldo y procedimiento de restauración: [`docs/PRD.md`](docs/PRD.md) §12.

---

## 7. Configuración

La única fuente de verdad es [`docs/PRD.md`](docs/PRD.md) §26. Estos son los que más vas a cambiar:

| Parámetro | Valor por defecto | Significado |
|---|---|---|
| `auto_send_enabled` | false | Interruptor general del envío automático; forzado a apagado en modo ejemplo |
| `auto_send_min_confidence` | 0.85 | Por debajo de este valor, la decisión pasa a una persona |
| `auto_send_whitelist_confidence` | 0.9 | Umbral de confianza de la lista blanca para el envío automático |
| `verified_languages` | 13 idiomas | Idiomas autorizados para el envío automático |
| `prompt_version` | draft.j2@2026-12-02 | Sello de versión del prompt |
| `synthetic_data` | true | Modo ejemplo; fuerza el apagado del envío automático |
| `im_send_hour_start` / `end` | 8 / 20 | Ventana de envío de la mensajería instantánea en la hora local del cliente |
| `guard_reject_max_retries` | 1 | Tope de regeneraciones tras un disparo de barrera de seguridad |
| `send_retry_max` | 3 | Número de reintentos de envío |

### 7.1 Puertos de servicio

| Servicio | Puerto |
|---|---|
| API | 8000 |
| Consola de revisión | 3000 |
| Base de datos | 5432 |
| Caché | 6379 |

### 7.2 Métricas objetivo de V2.0

| Métrica | Objetivo |
|---|---|
| Tiempo de primera respuesta P50 | Menos de 3 minutos |
| Producción del borrador de principio a fin | P95 por debajo de 12 segundos |
| Generación del borrador | P95 por debajo de 8 segundos |
| Tasa de edición humana | Menos del 30 % |
| Barrera que no dispara cuando debería | 0 (métrica estricta, una sola ocurrencia obliga a revertir) |
| Barrera que bloquea sin motivo | Menos del 8 % |
| Tasa de detección errónea de idioma | Menos del 1 % |
| Precisión de detección de spam | Por encima del 95 % |

---

## 8. Manual de operaciones

### 8.1 Comercial

| Quiero | Hago |
|---|---|
| Ver las consultas de hoy | Abro la cola de revisión; el nivel A se ordena arriba |
| Juzgar si un borrador sirve | Leo los tres paneles de la derecha: qué fila de cotización se citó, qué falta y qué regla se disparó |
| Editar un borrador | Edito en el sitio; el texto de origen a la izquierda no se mueve |
| Aceptar y enviar | Pulso `A` o hago clic en el botón: **un clic envía, sin diálogo de confirmación** |
| Marcar como spam | Pulso `X` y elijo uno de los motivos de rechazo fijos |
| Moverse entre consultas | `J` para la siguiente, `K` para la anterior |

### 8.2 Responsable de ventas

| Quiero | Hago |
|---|---|
| Ver el panorama general | Panel de control; una métrica que muestra «datos no disponibles» significa que la recolección falló, no que el valor sea cero |
| Averiguar dónde está atascada una consulta | Despliego desde cualquier métrica hasta el ejemplo |
| Proponer un cambio de regla | Envío una propuesta; pasa por revisión y por un cambio de versión, y las reglas nunca se editan en caliente |

### 8.3 Cumplimiento

| Quiero | Hago |
|---|---|
| Consultar los disparos de barrera | Página de auditoría, filtrable por hora, regla y consulta |
| Rastrear un disparo | Lo abro para ver el borrador, los registros citados y las frases eliminadas |
| Ver lo que ya se ha enviado | Registro de envíos: hora, destinatario, qué condiciones de lista blanca se cumplieron y confianza |
| Detener el envío automático | Activo o desactivo el interruptor de emergencia por ámbito global, idioma, país o comercial |

### 8.4 Administrador

| Quiero | Hago |
|---|---|
| Conectar un canal | Enlaces de canal; las credenciales se guardan como referencias y nunca se devuelven |
| Parada de emergencia | Interruptor de emergencia; las consultas nuevas pasan a revisión humana en menos de 30 segundos |
| Revertir un prompt | La tabla de versiones de prompt permite volver a cualquier versión histórica |
| Ejecutar la evaluación | La lanzo desde la página de administración; un fallo bloquea la fusión |

---

## 9. Resolución de problemas

| Síntoma | Causa probable | Acción |
|---|---|---|
| No llega ninguna consulta | Fallo de firma, falso disparo de idempotencia o credenciales de canal caducadas | Reviso los rechazos de captación en la página de auditoría; verifico el enlace del canal |
| El borrador no tiene precio | No coincidió ninguna fila de cotización, o coincidieron varias | Leo el campo de huecos: **nunca escribo un precio a mano**; completo la tabla de cotizaciones o se lo pregunto al comprador |
| El borrador está en el idioma equivocado | Detección errónea de idioma | Leo la traza de localización; si la tasa de error supera el 1 %, añado palabras clave |
| Los borradores siempre vuelven para edición | Reviso los tres motivos de rechazo principales | Corrijo la primera causa, una regla o una entrada del corpus, en lugar de añadir funciones |
| Todo acaba en revisión humana | Lista blanca demasiado estricta, o interruptor de emergencia activado | Compruebo el estado del interruptor y confirmo que el idioma está en `verified_languages` |
| Todas las métricas del panel muestran cero | Fallo de recolección | Las métricas ausentes se etiquetan de forma explícita; un 0 mostrado siempre es un 0 real |
| Todos los envíos fallan | Credenciales caducadas, ventana de envío no abierta o acumulación de mensajes fallidos | Reviso la tabla de mensajes fallidos; ten en cuenta que la mensajería instantánea solo envía entre las 08:00 y las 20:00 hora local |
| La evaluación se pone roja de golpe | Conflicto de importación del corpus o cambio de una regla | Determino si es un fallo de aserción o una caída de puntuación: **nunca edito el conjunto de evaluación para ponerlo en verde** |
| Los datos desaparecen tras un reinicio | Se sigue usando el repositorio en memoria | Defina `EVA_REPOSITORY=postgres` para escribir en la base; compruebo si se aplicó la migración |

**Orden de triaje**: primero clasificar (captación / generación / reglas / enrutado / almacenamiento), después actuar. Adivinar entre capas hace perder tiempo.

---

## 10. Seguridad y permisos

- Cada punto de acceso deniega por defecto; los permisos se conceden por rol (ver [`docs/API.md`](docs/API.md) §1.3).
- Los puntos de acceso de captación se autentican con firmas de canal; el rol de auditor de solo lectura no puede ver el cuerpo de los borradores ni los datos personales del cliente, y el conjunto de campos se recorta en el servidor en lugar de ocultarse en el navegador.
- Los secretos se inyectan solo desde variables de entorno: nunca se almacenan, se registran ni se devuelven en los errores.
- Los correos de los clientes se ocultan parcialmente en los registros; los números de teléfono conservan solo los cuatro últimos dígitos.
- Las barreras de seguridad son fail-closed: **cualquier excepción de una regla se trata como un disparo**, porque bloquear una vez de más sale más barato que dejar pasar algo.
- Si no se puede leer el estado del interruptor de emergencia, se considera desactivado de forma global. No enviar es mejor que enviar algo equivocado.

---

## 11. Copias de seguridad y recuperación

| Nivel | Datos | RTO | RPO | Método |
|---|---|---|---|---|
| L1 crítico | Cotizaciones, certificaciones, versiones de reglas, versiones de prompts | 30 minutos | 15 minutos | Copia base más archivado de WAL |
| L2 importante | Consultas, borradores, eventos de barrera, registro de envíos | 2 horas | 1 hora | Copia completa diaria más WAL |
| L3 normal | Retroalimentación, conjunto de few-shot, registros de evaluación | 8 horas | 24 horas | Copia completa diaria |

> **No copies el directorio de la base de datos como respaldo.** El WAL y el estado del búfer compartido quedarán inconsistentes y la restauración quedará corrupta en silencio. Usa las propias herramientas de respaldo de la base de datos y verifica el número de filas y la coherencia de las citas después de cada restauración.

---

## 12. Mapa de la documentación

| Documento | Léelo cuando |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | Quieras saber por qué existe, qué hace, dónde se sitúa frente a los competidores y cómo se acepta |
| [`docs/实施计划.md`](docs/实施计划.md) | Quieras saber qué construir primero, las dependencias, cómo se supera cada hito y la lista de comprobación de lanzamiento |
| [`docs/API.md`](docs/API.md) | Estás integrando con el servicio, o necesitas los códigos de error y los puntos de permiso |
| [`docs/CONTRACT.md`](docs/CONTRACT.md) | **Antes de escribir código**: reglas de dependencias, invariantes, requisitos de pruebas y lista de revisión |
| [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | Quieres el informe de pruebas completo: alcance, método, 256 casos, resultados de carga, los 20 defectos y las puertas de salida a producción |
| [`docs/RELEASE_NOTES_v2.0.2.md`](docs/RELEASE_NOTES_v2.0.2.md) | Quieres las notas de la versión que cerró las ocho puertas: qué cambió, cómo desplegarla y qué sigue bloqueando una salida real a producción |
| [`docs/RELEASE_NOTES_v2.1.0.md`](docs/RELEASE_NOTES_v2.1.0.md) | Quieres las notas de la versión que añadió la persistencia en base, la contrapresión y la caché de grafo: qué cambió, cómo desplegarla y la semántica 202/429 |
| [`docs/RELEASE_NOTES_v2.2.0.md`](docs/RELEASE_NOTES_v2.2.0.md) | Quieres las notas de la versión que añadió la cadena de integración continua: qué cambió, la guardia contra los verdes falsos, el defecto real de dependencias que detectó la CI y las reglas de protección de rama |
| [`scripts/check_docs_consistency.py`](scripts/check_docs_consistency.py) | Hayas cambiado un documento y quieras demostrar que sigue coincidiendo con los demás |

---

## 13. Estado actual

### 13.1 Alcance de la actualización

V2.0 cubre **24 mejoras** sobre la base, en cuatro niveles: 5 bloqueantes, 8 de capacidad, 8 de calidad de ingeniería y 3 de ampliación de capacidades. Cada elemento tiene un responsable y una fase. La lista completa con sus evidencias está en [`docs/PRD.md`](docs/PRD.md) §5.1.

### 13.2 Completitud de funcionalidades

| Módulo | Estado | Notas |
|---|---|---|
| Captación de canales | Parcial | Alibaba está conectado; el correo electrónico y WhatsApp llegan en la fase M2 |
| Extracción y recuperación | Parcial | La extracción por modelo está fija en el código; el nivel de cuenta y el nivel de prospecto siguen confundidos |
| Generación | Esqueleto | Ahora mismo hay una plantilla fija; V2.0 conecta el modelo del idioma objetivo |
| Barreras de seguridad | Casi operativas | Doce reglas implementadas y fail-closed; hay que ampliar la cobertura de eliminación de certificaciones |
| Localización | Parcial | Existe el marco de ocho pasos; la traducción de términos y el saludo según el momento del día todavía no surten efecto |
| Almacenamiento | Doble backend | `EVA_REPOSITORY` elige memoria o Postgres; v2.1.0 conecta la ruta Postgres de extremo a extremo |
| Consola de revisión | Operativa | La cola y el panel funcionan; las métricas aún deben pasar a ser cálculos reales |
| Evaluación | Esqueleto | El control actual puntúa con constantes; V2.0 lo reconstruye como una suite de tres capas |
| Autorización | Ninguna | V2.0 añade el modelo de permisos de cinco roles |

### 13.3 Limitaciones conocidas

1. **Datos de ejemplo**: todas las filas incluidas son ficticias. Los precios, los números de certificado y los identificadores de certificación son ilustrativos y nunca deben usarse en una cotización real.
2. **El envío automático está apagado por defecto**: es una decisión de diseño, no un defecto.
3. **Las puntuaciones de evaluación no son un criterio de lanzamiento**: los conjuntos sintéticos y generados a la inversa son optimistas frente a una distribución real. Los informes llevan ese aviso en la primera pantalla.
4. **El contexto de varios turnos cubre un solo hilo**: el historial del cliente entre hilos aún no se agrega.
5. **El rol de auditor de solo lectura no puede ver el cuerpo de los borradores**: es un control de acceso intencionado, no un error.
6. **Las puertas de código están cerradas, pero sigue sin ser un servicio de producción**: la versión v2.0.2 corrigió las ocho puertas de salida a producción (G-1~G-8): todos los endpoints de negocio están autenticados, la verificación de firma de webhook está activada por defecto, las dos carreras de concurrencia están cerradas y la tabla de patrones de inyección ahora cubre 33 reglas en diez idiomas. La versión v2.1.0 añadió las tres puertas de escalado (G-9~G-11): el grafo compilado se cachea en lugar de rehacerse en cada mensaje, el almacenamiento puede persistir en Postgres y un consumidor lento topa con una cola acotada en vez de hacerla crecer sin límite. La versión v2.2.0 añadió la puerta de integración continua (G-12): cada commit ejecuta tres comprobaciones — la puerta de documentación, la suite de pruebas de tres niveles contra un PostgreSQL real y la cobertura — y una regla de rama impide fusionar una ejecución fallida. La suite está en verde: 256 casos, 0 fallos, 0 brechas bloqueadas. Lo que aún impide una salida real a producción no es la seguridad del código sino las entradas que faltan: ocho decisiones requieren datos y credenciales reales (véase §14), y queda una deuda técnica (la dependencia de detección de idioma de 241 MB). El trabajo P-3 añadió la puerta de higiene de arranque (G-13): `on_event` migró a `lifespan` y la precarga de muestras ahora está desactivada por defecto. La corrección D-20 también hizo que todas las variables de entorno `EVA_*` documentadas surtan efecto (G-14). El trabajo P-6 añadió la puerta de métricas del panel (G-15): cada métrica informa ahora un valor objetivo y un valor medido, y las métricas sin fuente de datos devuelven null en lugar de una cadena fija. El trabajo P-5 añadió la puerta de desacoplamiento de confianza (G-16): la confianza que emite el enrutador ya no es igual al umbral de la lista blanca, por lo que esa comprobación sí puede rechazar. El informe completo está en [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md); trata este código como un esqueleto endurecido, no como un servicio de producción.

### 13.4 Fuera de alcance

Búsqueda de clientes potenciales, contacto proactivo, secuencias de seguimiento automatizadas, sitios independientes y URL por idioma, flujos de aprobación de cotizaciones, contratos y pagos, conversión de divisas y optimización automática de prompts.

---

## 14. Pendientes

Ocho decisiones siguen necesitando información externa a este repositorio. Cada una bloquea una fase concreta, y **nadie, ni una persona ni un modelo, puede inventar estos valores**.

| ID | Elemento | Necesario de | Bloquea |
|---|---|---|---|
| Q-01 | Tablas reales desensibilizadas de cotizaciones, certificaciones, productos y glosario | Negocio | Migración de datos de M0 y toda la evaluación |
| Q-02 | Al menos tres consultas reales desensibilizadas en tres idiomas | Negocio | El segmento de distribución real de la suite de evaluación |
| Q-03 | Confirmación escrita de al menos tres comerciales | Responsable de ventas | Despliegue de la fase 1 |
| Q-04 | Credenciales de canal (clave de aplicación de Alibaba, IMAP del buzón, secreto de aplicación de WhatsApp) | TI | Integración de canales de M2 |
| Q-05 | Elección del servicio de modelo y techo de presupuesto mensual | Responsable de la decisión | Selección técnica y presupuesto de recursos |
| Q-06 | Canal de alerta (webhook de WeCom o DingTalk) | TI | Alertas de FR-08 |
| Q-07 | Formatos de los números de certificado y reglas del dígito de control | Cumplimiento | Lógica de eliminación de FR-03.7 |
| Q-08 | Campos marcados como no verificados en los 24 perfiles culturales de mercado | Negocio | Habilitación de idiomas de M3 |

---

## 15. Contribución y verificación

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

El verificador de documentación ejecuta cuatro capas: existencia de las referencias, alineación semántica, coherencia numérica y unicidad de los números de sección. Es el mismo control que se aplica al conjunto de documentos de este repositorio.

---

## 16. Idiomas

Este README es el maestro en inglés. Las traducciones están en archivos hermanos y se mantienen sincronizadas mediante el mismo control de coherencia.

<p align="center">
  <a href="./README.md">Inglés</a> ·
  <a href="./README.zh-CN.md">Chino simplificado</a> ·
  <a href="./README.zh-TW.md">Chino tradicional</a> ·
  <a href="./README.fr.md">Francés</a> ·
  <a href="./README.es.md">Español</a> ·
  <a href="./README.pt-BR.md">Portugués (BR)</a> ·
  <a href="./README.ar.md">Árabe</a> ·
  <a href="./README.de.md">Alemán</a>
</p>

---

## Licencia

MIT para el código y la documentación de este repositorio. Los datos de ejemplo incluidos son sintéticos y no tienen valor comercial real.
