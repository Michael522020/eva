# Eva · Agente multilingue de resposta a consultas

<p align="center">
  <b>Idiomas:</b>
  <a href="./README.md">Inglês</a> ·
  <a href="./README.zh-CN.md">Chinês simplificado</a> ·
  <a href="./README.zh-TW.md">Chinês tradicional</a> ·
  <a href="./README.fr.md">Francês</a> ·
  <a href="./README.es.md">Espanhol</a> ·
  <a href="./README.pt-BR.md">Português (BR)</a> ·
  <a href="./README.ar.md">Árabe</a> ·
  <a href="./README.de.md">Alemão</a>
</p>

> Um agente de tratamento de consultas para fabricantes voltados à exportação. Recebe consultas comerciais de entrada a qualquer hora, prepara uma resposta no idioma do próprio comprador e **recusa-se a enviar qualquer coisa por conta própria quando um número ou um certificado possa estar errado.**
>
> **Status do repositório:** o código em `main` é o esqueleto da V1.0. O plano de atualização para a V2.0 está em [`docs/PRD.md`](docs/PRD.md) e é acompanhado em [`docs/实施计划.md`](docs/实施计划.md). Veja [Situação atual](#13-current-status) para saber o que realmente funciona hoje.

| | |
|---|---|
| Versão do documento | v1.0 |
| Versão do projeto | Eva V2.0 (atualização planejada) |
| Commit base | `7277a23` (2026-10-27) |
| Pilha tecnológica | Python 3.11 · FastAPI · LangGraph · Postgres + pgvector · Redis · Next.js |

---

## 1. O que é isto

**Em três frases:**

1. Recebe consultas comerciais da Alibaba.com, de e-mail e do WhatsApp, detecta o idioma do comprador e consulta os registros correspondentes de produto, cotação e certificação.
2. Escreve um rascunho de resposta no idioma do próprio comprador, e cada valor desse rascunho remete a uma linha específica da tabela de cotação.
3. Executa doze regras de proteção antes que qualquer coisa possa sair. **Uma cotação, um cliente novo ou o acionamento de uma única regra de proteção exigem revisão humana — nunca envio automático.**

### Tabela de capacidades

| Capacidade | Status | Observações |
|---|---|---|
| Entrada multicanal | Somente Alibaba em `main`; a V2.0 adiciona e-mail e WhatsApp, para três canais no total | Verificação de assinatura, idempotência, agregação de conversas |
| Detecção de idioma | 13 idiomas verificados, 24 perfis culturais de mercado | `pt-BR` é imposto para o Brasil; palavras-gatilho em espanhol são proibidas na saída em português |
| Rastreabilidade de cotações | Cada valor deve ser igual à linha de cotação citada | Se não for encontrada, a lacuna é registrada — nunca estimada |
| Verificação de certificação | 12 famílias de certificação, as vencidas são excluídas | Uma alegação falsa de certificação é removida e escalada |
| Controle das regras de proteção | 12 regras, todas fail-closed | Uma regra que lança erro é tratada como um acionamento |
| Localização | 8 passos determinísticos, sem chamadas ao modelo | Termos, unidades, moeda, datas, tratamento, saudação, feriados, extensão |
| Console de revisão | Uma tela com tudo o que é preciso para decidir | Operado por teclado, aceitação em um clique, sem segunda confirmação |
| Ciclo de feedback | Edições humanas retornam ao few-shot, com peso acima do histórico | 14 motivos fixos de rejeição, sem texto livre |
| Controle de avaliação | Suíte de 60 casos, duas camadas de controle | Pontuações sintéticas não são explicitamente critério de lançamento |
| Kill switch | Global / idioma / país / vendedor | Novas consultas vão para revisão humana em até 30 segundos |

---

## 2. Arquitetura

```mermaid
graph TB
    subgraph CH["Entrada"]
        AL[Alibaba.com]
        ML[E-mail IMAP]
        WA[WhatsApp]
        AD["Adaptador de canal<br/>verificar · normalizar"]
    end
    subgraph GOV["Governança da entrada"]
        DEDUP["Idempotência"]
        SPAM["Triagem de spam"]
        SESS["Agregação de conversas"]
    end
    subgraph AGENT["Cadeia do agente · LangGraph, 11 nós"]
        direction LR
        N1[normalizar] --> N2[intenção] --> N3[nível] --> N4[cliente] --> N5[recuperar]
        N5 --> N6[planejar] --> N7[gerar] --> N8[localizar] --> N9[proteger] --> N10[rotear] --> N11[persistir]
    end
    subgraph DATA["Conhecimento e regras"]
        PG[("Postgres + pgvector<br/>cotações · certificados · glossário · cultura")]
        GL["12 regras de proteção"]
        CP["Perfis culturais · 24 mercados"]
    end
    subgraph OPS["Revisão e operações"]
        QC[Fila de revisão]
        DASH[Painel]
        AUDIT[Registro de auditoria]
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
    KS -. ativo .-> N10
```

**Regras de camadas**: a camada de regras de proteção apenas decide, a camada de conhecimento apenas produz fatos, a camada de geração apenas escreve prosa, a camada de localização apenas aplica transformações determinísticas, a camada de roteamento apenas escolhe uma ação. Regras completas em [`docs/CONTRACT.md`](docs/CONTRACT.md).

---

## 3. Fluxo principal

### 3.1 Uma consulta, de ponta a ponta

```mermaid
flowchart TD
    A[Consulta recebida] --> B{Assinatura válida?}
    B -- não --> B1[Rejeitar e auditar]
    B -- sim --> C{Já processada?}
    C -- sim --> C1[Devolver marcador de duplicata]
    C -- não --> D[Normalizar]
    D --> E[Triagem de spam]
    E --> F{Nível D?}
    F -- sim --> F1[Arquivar com rastreio]
    F -- não --> G[Agregar histórico da conversa]
    G --> H[Intenção e nível de lead]
    H --> I[Correspondência de cliente e decisão de idioma]
    I --> J[Recuperar cotações, certificados, termos, few-shot]
    J --> K{Exatamente uma linha de cotação?}
    K -- não --> K1[Registrar lacuna, não estimar]
    K -- sim --> L[Planejar pontos de resposta e até 2 perguntas]
    L --> M[Gerar no idioma alvo]
    M --> N[Localizar em 8 passos]
    N --> O[Doze regras de proteção, fail-closed]
    O --> P{Houve acionamento?}
    P -- sim --> P1[Remover ou rejeitar]
    P -- não --> Q[Rotear]
    P1 --> Q
    Q --> R{Ação}
    R -- envio automático --> S[Enviar dentro da janela local do cliente]
    R -- revisão humana --> T[Enfileirar para revisão]
    R -- escalar --> U[Encaminhar para conformidade]
    R -- rejeitar --> V[Arquivar]
    S --> W[Persistir e gravar a auditoria]
    T --> W
    U --> W
    V --> W
```

### 3.2 Os oito passos de localização

```mermaid
flowchart LR
    L1[1 fixação de termos] --> L2[2 unidades] --> L3[3 moeda] --> L4[4 datas]
    L4 --> L5[5 tratamento] --> L6[6 momento do dia] --> L7[7 feriados] --> L8[8 extensão]
    L8 --> T["emitir localize_trace<br/>visível no console de revisão"]
```

Cada passo é gravado em `localize_trace`, de modo que o revisor possa ver exatamente quais transformações foram aplicadas a um rascunho específico.

---

## 4. Sequência principal

```mermaid
sequenceDiagram
    participant B as Comprador
    participant CH as Canal
    participant API as API
    participant AG as Agente
    participant LLM as Modelo
    participant GR as Regras de proteção
    participant DB as Postgres
    participant R as Vendedor
    participant UI as Console de revisão

    B->>CH: Consulta (alemão, modelo + quantidade + prazo de entrega)
    CH->>API: Callback de webhook
    API->>API: Verificar assinatura e idempotência
    API->>AG: Enfileirar
    AG->>DB: Carregar o contexto da conversa
    AG->>AG: Extrair, classificar, decidir o idioma
    AG->>DB: Recuperar cotação e certificados
    AG->>LLM: Gerar no idioma alvo
    LLM-->>AG: Rascunho em alemão
    AG->>AG: Localizar em 8 passos
    AG->>GR: Doze regras de proteção
    GR-->>AG: Conjunto de acionamentos
    AG->>AG: Rotear (uma cotação obriga a revisão humana)
    AG->>DB: Persistir a decisão e os eventos de regra
    AG->>UI: Adicionar à fila de revisão
    API-->>CH: Resposta envelopeada
    R->>UI: Abrir a fila
    UI-->>R: Origem, rascunho, linha citada, lacunas, regras, rastreio
    R->>UI: Editar e aceitar
    UI->>DB: Gravar feedback (original, final, diff, motivo)
    DB->>DB: O rascunho editado entra no few-shot, com peso acima do histórico
```

---

## 5. Início rápido

### 5.1 Requisitos

Python 3.11 ou 3.12, [`uv`](https://docs.astral.sh/uv/), Node.js 20, Docker.

### 5.2 Como executar

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

Em um segundo terminal:

```bash
cd apps/console
npm install
npm run dev
```

Abra `http://127.0.0.1:3000/review`. A fila contém três consultas de exemplo: um e-mail em alemão, uma consulta da Alibaba em inglês e uma mensagem de WhatsApp em português do Brasil.

### 5.3 Teste de fumaça

```bash
# one sample
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json

# push the same Alibaba payload twice; the second returns {"duplicate": true}
uv run python -m eva_core.agent.run --sample docs/inbound_samples/en_alibaba.json

# evaluation gate (V2.0)
uv run python -m eva_evals.run --gate
```

### 5.4 Antes de usar dados reais

1. Coloque os arquivos reais `products.csv`, `quotes.csv`, `certifications.csv` e `glossary.csv` em `data/seeds/` — **não** em `_synthetic`.
2. Prepare pelo menos três consultas reais desensibilizadas em `docs/inbound_samples/`.
3. Confirme que pelo menos três vendedores participarão da revisão humana.
4. Percorra a lista de verificação de lançamento em [`docs/实施计划.md`](docs/实施计划.md) §8.

> **Modo de dados de exemplo**: o envio automático é forçado a desligado no código, as leituras registram `[SYNTHETIC DATA]` e os rascunhos só podem entrar na revisão humana. **Nunca use isso para uma cotação real.**

---

## 6. Estrutura de diretórios e volumes de dados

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

**Volumes de dados**: `data/` (corpus, persistido no host), volumes Docker (dados do Postgres, persistência do Redis). Metas de backup e procedimento de restauração: [`docs/PRD.md`](docs/PRD.md) §12.

---

## 7. Configuração

A fonte única da verdade é [`docs/PRD.md`](docs/PRD.md) §26. Os que você mais altera:

| Parâmetro | Padrão | Significado |
|---|---|---|
| `auto_send_enabled` | false | Interruptor geral do envio automático; forçado a desligado no modo de exemplo |
| `auto_send_min_confidence` | 0.85 | Abaixo disso, a decisão vai para um humano |
| `auto_send_whitelist_confidence` | 0.9 | Limiar de confiança da lista branca para o envio automático |
| `verified_languages` | 13 idiomas | Idiomas com envio automático permitido |
| `prompt_version` | draft.j2@2026-12-02 | Carimbo de versão do prompt |
| `synthetic_data` | true | Modo de exemplo; força o envio automático a desligado |
| `im_send_hour_start` / `end` | 8 / 20 | Janela de envio de mensagens instantâneas no horário local do cliente |
| `guard_reject_max_retries` | 1 | Limite máximo de regenerações após o acionamento de uma regra de proteção |
| `send_retry_max` | 3 | Número de novas tentativas de envio |

### 7.1 Portas dos serviços

| Serviço | Porta |
|---|---|
| API | 8000 |
| Console de revisão | 3000 |
| Banco de dados | 5432 |
| Cache | 6379 |

### 7.2 Métricas-alvo da V2.0

| Métrica | Alvo |
|---|---|
| Tempo da primeira resposta P50 | Menos de 3 minutos |
| Produção de rascunho de ponta a ponta | P95 abaixo de 12 segundos |
| Geração de rascunho | P95 abaixo de 8 segundos |
| Taxa de edição humana | Abaixo de 30% |
| Falha de bloqueio da regra de proteção | 0 (métrica rígida, uma ocorrência dispara rollback) |
| Bloqueio indevido da regra de proteção | Abaixo de 8% |
| Taxa de detecção incorreta de idioma | Abaixo de 1% |
| Precisão da detecção de spam | Acima de 95% |

---

## 8. Manual de operações

### 8.1 Vendedor

| Quero | Faça isto |
|---|---|
| Ver as consultas de hoje | Abra a fila de revisão; o nível A sobe para o topo |
| Julgar se um rascunho é utilizável | Leia os três painéis à direita: qual linha de cotação foi citada, o que falta, qual regra foi acionada |
| Editar um rascunho | Edite no lugar; o texto original à esquerda permanece |
| Aceitar e enviar | Pressione `A` ou clique no botão — **um clique envia, sem diálogo de confirmação** |
| Marcar como spam | Pressione `X` e escolha um dos motivos fixos de rejeição |
| Navegar entre consultas | `J` para a próxima, `K` para a anterior |

### 8.2 Líder comercial

| Quero | Faça isto |
|---|---|
| Ver o panorama geral | Painel; uma métrica exibindo "dados indisponíveis" significa falha na coleta, não zero |
| Descobrir onde uma consulta está travada | Desça de qualquer métrica até a amostra |
| Propor uma alteração de regra | Envie uma proposta; ela passa por revisão e por um incremento de versão — as regras nunca são editadas em produção |

### 8.3 Conformidade

| Quero | Faça isto |
|---|---|
| Consultar os acionamentos de regra | Página de auditoria, filtrável por tempo, regra e consulta |
| Rastrear um acionamento | Abra-o para ver o rascunho, os registros citados e as frases removidas |
| Ver o que já foi enviado | Registro de envios: hora, destinatário, quais condições da lista branca foram atendidas, confiança |
| Parar o envio automático | Alterne o kill switch por global, idioma, país ou vendedor |

### 8.4 Administrador

| Quero | Faça isto |
|---|---|
| Conectar um canal | Vínculos de canal; as credenciais são armazenadas como referências e nunca são devolvidas |
| Parada de emergência | Kill switch; novas consultas vão para revisão humana em até 30 segundos |
| Reverter um prompt | A tabela de versões de prompt permite reverter para qualquer versão histórica |
| Executar a avaliação | Acione pela página de administração; uma falha bloqueia o merge |

---

## 9. Solução de problemas

| Sintoma | Causa provável | Ação |
|---|---|---|
| Nenhuma consulta chega | Falha de assinatura, falso acionamento de idempotência ou credenciais de canal expiradas | Verifique as rejeições de entrada na página de auditoria; confirme o vínculo do canal |
| O rascunho não tem preço | Nenhuma linha de cotação correspondeu, ou mais de uma correspondeu | Leia o campo de lacuna — **nunca preencha um preço à mão**; ou complete a tabela de cotação ou pergunte ao comprador |
| O rascunho está no idioma errado | Detecção incorreta de idioma | Leia o rastreio de localização; se a taxa de erro passar de 1%, adicione palavras de ativação |
| Os rascunhos voltam para edição | Verifique os três principais motivos de rejeição | Corrija o motivo número um — uma regra ou uma entrada do corpus — em vez de adicionar recursos |
| Tudo cai em revisão humana | Lista branca restritiva demais ou kill switch ligado | Verifique o estado do interruptor e confirme que o idioma está em `verified_languages` |
| Todas as métricas do painel mostram zero | Falha na coleta | Métricas ausentes são rotuladas explicitamente; um 0 exibido é sempre um 0 real |
| Todos os envios falham | Credenciais expiradas, janela de envio fechada ou acúmulo de mensagens em dead-letter | Verifique a tabela de dead-letter; observe que mensagens instantâneas só são enviadas entre 08:00 e 20:00 no horário local |
| A avaliação fica vermelha de repente | Conflito na importação do corpus ou alteração de regra | Determine se é falha de asserção ou queda de pontuação — **nunca edite o conjunto de avaliação para deixá-la verde** |
| Os dados somem após reiniciar | Ainda usando o repositório em memória | Defina `EVA_REPOSITORY=postgres` para gravar no banco; verifique se a migração foi aplicada |

**Ordem de triagem**: classifique primeiro (entrada / geração / regras / roteamento / armazenamento), depois aja. Adivinhar entre camadas desperdiça tempo.

---

## 10. Segurança e permissões

- Todo endpoint nega por padrão; as permissões são concedidas por papel (veja [`docs/API.md`](docs/API.md) §1.3).
- Os endpoints de entrada autenticam com assinaturas de canal; o papel de auditor somente leitura não vê o corpo dos rascunhos nem os dados pessoais de clientes, e o conjunto de campos é reduzido no servidor, não escondido no navegador.
- Segredos são injetados apenas por variáveis de ambiente — nunca armazenados, registrados em log ou exibidos em erros.
- E-mails de clientes são parcialmente mascarados nos logs; números de telefone mantêm apenas os quatro últimos dígitos.
- As regras de proteção são fail-closed: **qualquer exceção em uma regra é tratada como um acionamento**, porque bloquear demais uma vez custa menos do que deixar algo passar.
- Se o estado do kill switch não puder ser lido, ele é tratado como desligado globalmente. Deixar de enviar é melhor do que enviar algo errado.

---

## 11. Backup e recuperação

| Nível | Dados | RTO | RPO | Método |
|---|---|---|---|---|
| L1 crítico | Cotações, certificações, versões de regras, versões de prompt | 30 minutos | 15 minutos | Backup base mais arquivamento de WAL |
| L2 importante | Consultas, rascunhos, eventos de regra, registro de envios | 2 horas | 1 hora | Backup completo diário mais WAL |
| L3 comum | Feedback, conjunto few-shot, registros de avaliação | 8 horas | 24 horas | Backup completo diário |

> **Não copie o diretório do banco de dados como backup.** O estado do WAL e dos buffers compartilhados ficará inconsistente e a restauração será silenciosamente corrompida. Use a ferramenta de backup do próprio banco e verifique a contagem de linhas e a consistência das citações após cada restauração.

---

## 12. Mapa da documentação

| Documento | Leia quando |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | Você quiser saber por que isto existe, o que faz, como se posiciona frente aos concorrentes e como é aceito |
| [`docs/实施计划.md`](docs/实施计划.md) | Você quiser saber o que construir primeiro, as dependências, como cada portão é aprovado e a lista de verificação de lançamento |
| [`docs/API.md`](docs/API.md) | Você estiver integrando com o serviço ou precisar dos códigos de erro e dos pontos de permissão |
| [`docs/CONTRACT.md`](docs/CONTRACT.md) | **Antes de escrever código** — regras de dependência, invariantes, requisitos de teste, lista de revisão |
| [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | Você quer o relatório de testes completo: escopo, método, 256 casos, resultados de carga, os 20 defeitos e os gates de liberação |
| [`docs/RELEASE_NOTES_v2.0.2.md`](docs/RELEASE_NOTES_v2.0.2.md) | Você quer as notas da versão que fechou os oito gates: o que mudou, como implantá-la e o que ainda bloqueia uma liberação real |
| [`docs/RELEASE_NOTES_v2.1.0.md`](docs/RELEASE_NOTES_v2.1.0.md) | Você quer as notas da versão que acrescentou persistência em banco, contrapressão e cache de grafo: o que mudou, como implantar e a semântica 202/429 |
| [`docs/RELEASE_NOTES_v2.2.0.md`](docs/RELEASE_NOTES_v2.2.0.md) | Você quer as notas da versão que acrescentou a esteira de integração contínua: o que mudou, a proteção contra verdes falsos, o defeito real de dependência que a CI pegou e as regras de proteção de branch |
| [`scripts/check_docs_consistency.py`](scripts/check_docs_consistency.py) | Você alterou um documento e quer provar que ele ainda concorda com os demais |

---

## 13. Situação atual

### 13.1 Escopo da atualização

A V2.0 cobre **24 melhorias** sobre a linha de base, em quatro camadas: 5 bloqueadoras, 8 de capacidade, 8 de qualidade de engenharia e 3 de extensão de capacidade. Cada item tem um responsável e uma fase. A lista completa com as evidências está em [`docs/PRD.md`](docs/PRD.md) §5.1.

### 13.2 Completude das funcionalidades

| Módulo | Status | Observações |
|---|---|---|
| Entrada por canal | Parcial | Alibaba conectada; e-mail e WhatsApp chegam na fase M2 |
| Extração e recuperação | Parcial | A extração por modelo está fixada em código; o nível de conta e o nível de lead ainda estão confundidos |
| Geração | Esqueleto | Atualmente um template fixo; a V2.0 conecta o modelo do idioma alvo |
| Regras de proteção | Majoritariamente funcionando | Doze regras implementadas e fail-closed; a cobertura da remoção de certificações precisa ser ampliada |
| Localização | Parcial | O framework de oito passos existe; a tradução de termos e a saudação por momento do dia ainda não têm efeito |
| Armazenamento | Backend duplo | `EVA_REPOSITORY` escolhe memória ou Postgres; a v2.1.0 conecta o caminho Postgres de ponta a ponta |
| Console de revisão | Funcionando | Fila e painel rodam; as métricas ainda precisam se tornar computações reais |
| Avaliação | Esqueleto | O portão atual pontua com constantes; a V2.0 o reconstrói como uma suíte de três camadas |
| Autorização | Nenhuma | A V2.0 adiciona o modelo de permissões de cinco papéis |

### 13.3 Limitações conhecidas

1. **Dados de exemplo**: toda linha incluída é fictícia. Preços, números de certificado e IDs de certificado são ilustrativos e nunca devem ser usados para uma cotação real.
2. **O envio automático é desligado por padrão**: isso é uma decisão de projeto, não um defeito.
3. **As pontuações de avaliação não são critério de lançamento**: conjuntos sintéticos e gerados por reversão rodam otimistas diante de uma distribuição real. Os relatórios carregam esse aviso na primeira tela.
4. **O contexto de múltiplos turnos cobre apenas uma conversa**: o histórico do cliente entre conversas ainda não é agregado.
5. **O papel de auditor somente leitura não vê o corpo dos rascunhos**: isso é controle de acesso intencional, não um bug.
6. **Os gates de código estão fechados, mas ainda não é um serviço de produção**: a versão v2.0.2 corrigiu todos os oito gates de liberação (G-1~G-8) — todos os endpoints de negócio estão autenticados, a verificação de assinatura de webhook está ligada por padrão, as duas corridas de concorrência foram fechadas e a tabela de padrões de injeção agora cobre 33 regras em dez idiomas. A versão v2.1.0 acrescentou os três gates de escala (G-9~G-11): o grafo compilado fica em cache em vez de ser refeito a cada mensagem, o armazenamento pode persistir no Postgres e um consumidor lento esbarra em uma fila limitada em vez de fazê-la crescer sem limite. A versão v2.2.0 acrescentou o gate de integração contínua (G-12): cada commit roda três verificações — o gate de documentação, a suíte de testes de três camadas contra um PostgreSQL real e a cobertura — e uma regra de branch impede a mesclagem de uma execução com falha. A suíte está verde: 256 casos, 0 falhas, 0 lacunas bloqueadas. O que ainda impede uma liberação real não é a segurança do código, mas as entradas que faltam: oito decisões exigem dados de negócio e credenciais reais (veja §14), e resta uma dívida técnica (a dependência de detecção de idioma de 241 MB). O trabalho P-3 acrescentou o gate de higiene de inicialização (G-13): `on_event` migrou para `lifespan` e a pré-carga de amostras agora é desativada por padrão. A correção D-20 também fez com que todas as variáveis de ambiente `EVA_*` documentadas fossem aplicadas (G-14). O trabalho P-6 acrescentou o gate de métricas do painel (G-15): cada métrica agora informa um valor-alvo e um valor medido, e métricas sem fonte de dados retornam null em vez de uma string fixa. O trabalho P-5 acrescentou o gate de desacoplamento de confiança (G-16): a confiança emitida pelo roteador não é mais igual ao limite da lista branca, de modo que essa verificação pode de fato rejeitar. O relatório completo está em [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md); trate este código como um esqueleto endurecido, não como um serviço de produção.

### 13.4 Fora de escopo

Geração de leads, prospecção ativa, sequências automatizadas de acompanhamento, sites próprios e URLs por idioma, fluxos de aprovação de cotação, contratos e pagamentos, conversão de moeda, otimização automática de prompts.

---

## 14. Itens em aberto

Oito decisões ainda precisam de informação de fora deste repositório. Cada uma bloqueia uma fase específica, e **ninguém — humano ou modelo — pode inventar esses valores**.

| ID | Item | Necessário de | Bloqueia |
|---|---|---|---|
| Q-01 | Tabelas reais desensibilizadas de cotação, certificação, produto e glossário | Negócio | Migração de dados da M0 e toda a avaliação |
| Q-02 | Pelo menos três consultas reais desensibilizadas em três idiomas | Negócio | O segmento de distribuição real da suíte de avaliação |
| Q-03 | Confirmação por escrito de pelo menos três vendedores | Líder comercial | Implantação da fase 1 |
| Q-04 | Credenciais de canal (app key da Alibaba, IMAP da caixa de correio, app secret do WhatsApp) | TI | Integração de canais da M2 |
| Q-05 | Escolha do serviço de modelo e teto do orçamento mensal | Responsável pela decisão | Seleção técnica e orçamento de recursos |
| Q-06 | Canal de alertas (webhook do WeCom ou do DingTalk) | TI | Alertas do FR-08 |
| Q-07 | Formatos de número de certificado e regras de dígito verificador | Conformidade | Lógica de remoção do FR-03.7 |
| Q-08 | Campos marcados como não verificados nos 24 perfis culturais de mercado | Negócio | Habilitação de idiomas da M3 |

---

## 15. Contribuição e verificação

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

O verificador de documentação executa quatro camadas: existência das referências, alinhamento semântico, consistência numérica e unicidade dos números de seção. É o mesmo portão usado no próprio conjunto de documentos deste repositório.

---

## 16. Idiomas

Este README é o original em inglês. As traduções ficam em arquivos irmãos e permanecem sincronizadas pelo mesmo portão de consistência.

<p align="center">
  <a href="./README.md">Inglês</a> ·
  <a href="./README.zh-CN.md">Chinês simplificado</a> ·
  <a href="./README.zh-TW.md">Chinês tradicional</a> ·
  <a href="./README.fr.md">Francês</a> ·
  <a href="./README.es.md">Espanhol</a> ·
  <a href="./README.pt-BR.md">Português (BR)</a> ·
  <a href="./README.ar.md">Árabe</a> ·
  <a href="./README.de.md">Alemão</a>
</p>

---

## Licença

MIT para o código e a documentação deste repositório. Os dados de exemplo incluídos são sintéticos e não têm valor comercial real.
