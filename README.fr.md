# Eva · Agent de réponse multilingue aux demandes

<p align="center">
  <b>Langues :</b>
  <a href="./README.md">Anglais</a> ·
  <a href="./README.zh-CN.md">Chinois simplifié</a> ·
  <a href="./README.zh-TW.md">Chinois traditionnel</a> ·
  <a href="./README.fr.md">Français</a> ·
  <a href="./README.es.md">Espagnol</a> ·
  <a href="./README.pt-BR.md">Portugais (BR)</a> ·
  <a href="./README.ar.md">Arabe</a> ·
  <a href="./README.de.md">Allemand</a>
</p>

> Un agent de traitement des demandes pour les fabricants orientés à l'export. Il prend en charge les demandes commerciales entrantes 24 h/24, rédige une réponse dans la langue de l'acheteur, et **refuse d'envoyer quoi que ce soit de sa propre initiative lorsqu'un chiffre ou un certificat risque d'être erroné.**
>
> **Statut du dépôt :** le code sur `main` est le squelette V1.0. Le plan de mise à niveau V2.0 se trouve dans [`docs/PRD.md`](docs/PRD.md) et est suivi dans [`docs/实施计划.md`](docs/实施计划.md). Voir [État actuel](#13-current-status) pour ce qui fonctionne réellement aujourd'hui.

| | |
|---|---|
| Version du document | v1.0 |
| Version du projet | Eva V2.0 (mise à niveau prévue) |
| Commit de référence | `7277a23` (2026-10-27) |
| Pile technique | Python 3.11 · FastAPI · LangGraph · Postgres + pgvector · Redis · Next.js |

---

## 1. De quoi s'agit-il

**En trois phrases** :

1. Il reçoit les demandes commerciales d'Alibaba.com, des e-mails et de WhatsApp, détecte la langue de l'acheteur, et recherche les enregistrements correspondants de produit, de devis et de certification.
2. Il rédige un brouillon de réponse dans la langue de l'acheteur, et chaque montant de ce brouillon renvoie à une ligne précise du tableau des devis.
3. Il exécute douze règles de garde-fou avant que quoi que ce soit ne puisse sortir. **Un devis, un nouveau client, ou le déclenchement d'une seule règle de garde-fou impose une relecture humaine — jamais un envoi automatique.**

### Tableau des capacités

| Capacité | Statut | Remarques |
|---|---|---|
| Collecte multicanal | Alibaba uniquement sur `main` ; V2.0 ajoute l'e-mail et WhatsApp, pour trois canaux au total | Vérification de signature, idempotence, agrégation des fils |
| Détection de la langue | 13 langues vérifiées, 24 profils culturels de marché | `pt-BR` est imposé pour le Brésil ; les mots déclencheurs espagnols sont interdits dans une sortie en portugais |
| Traçabilité des devis | Chaque montant doit être égal à la ligne de devis citée | Si elle est introuvable, l'écart est consigné — jamais estimé |
| Contrôle des certifications | 12 familles de certifications, celles expirées sont exclues | Une déclaration de certification fausse est retirée et remontée |
| Garde-fous | 12 règles, toutes en fail-closed | Une règle qui lève une exception est traitée comme un déclenchement |
| Localisation | 8 étapes déterministes, aucun appel de modèle | Termes, unités, devise, dates, formule d'appel, salutation, jours fériés, longueur |
| Console de relecture | Un seul écran avec tout ce qu'il faut pour décider | Pilotage au clavier, acceptation en un clic, pas de seconde confirmation |
| Boucle de retour | Les modifications humaines alimentent le few-shot, pondérées au-dessus de l'historique | 14 motifs de rejet fixes, texte libre non autorisé |
| Contrôle d'évaluation | Suite de 60 cas, deux niveaux de contrôle | Les scores synthétiques ne sont explicitement pas un critère de lancement |
| Arrêt d'urgence | Global / langue / pays / commercial | Les nouvelles demandes passent en relecture humaine sous 30 secondes |

---

## 2. Architecture

```mermaid
graph TB
    subgraph CH["Collecte"]
        AL[Alibaba.com]
        ML[Email IMAP]
        WA[WhatsApp]
        AD["Adaptateur de canal<br/>vérifier · normaliser"]
    end
    subgraph GOV["Gouvernance de la collecte"]
        DEDUP["Idempotence"]
        SPAM["Triage anti-spam"]
        SESS["Agrégation des fils"]
    end
    subgraph AGENT["Chaîne d'agent · LangGraph, 11 nœuds"]
        direction LR
        N1[normaliser] --> N2[intention] --> N3[niveau] --> N4[client] --> N5[rechercher]
        N5 --> N6[planifier] --> N7[générer] --> N8[localiser] --> N9[garde-fous] --> N10[acheminer] --> N11[persister]
    end
    subgraph DATA["Connaissances et règles"]
        PG[("Postgres + pgvector<br/>devis · certificats · glossaire · cultures")]
        GL["12 règles de garde-fou"]
        CP["Profils culturels · 24 marchés"]
    end
    subgraph OPS["Relecture et opérations"]
        QC[File de relecture]
        DASH[Tableau de bord]
        AUDIT[Journal d'audit]
        KS[Arrêt d'urgence]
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
    KS -. actif .-> N10
```

**Règles de superposition** : la couche des garde-fous décide seulement, la couche des connaissances produit seulement des faits, la couche de génération rédige seulement de la prose, la couche de localisation applique seulement des transformations déterministes, la couche d'acheminement choisit seulement une action. Règles complètes dans [`docs/CONTRACT.md`](docs/CONTRACT.md).

---

## 3. Flux principal

### 3.1 Une demande, de bout en bout

```mermaid
flowchart TD
    A[Demande reçue] --> B{Signature valide?}
    B -- non --> B1[Rejeter et auditer]
    B -- oui --> C{Déjà traitée?}
    C -- oui --> C1[Renvoyer le marqueur de doublon]
    C -- non --> D[Normaliser]
    D --> E[Triage anti-spam]
    E --> F{Niveau D?}
    F -- oui --> F1[Archiver avec trace]
    F -- non --> G[Agréger historique du fil]
    G --> H[Intention et niveau de prospect]
    H --> I[Correspondance client et décision de langue]
    I --> J[Récupérer devis, certificats, conditions, few-shot]
    J --> K{Exactement une ligne de devis?}
    K -- non --> K1[Consigner le manque, ne pas estimer]
    K -- oui --> L[Planifier les points de réponse et 2 questions max]
    L --> M[Générer dans la langue cible]
    M --> N[Localiser en 8 étapes]
    N --> O[Douze garde-fous, fail-closed]
    O --> P{Déclenchement?}
    P -- oui --> P1[Retirer ou rejeter]
    P -- non --> Q[Acheminer]
    P1 --> Q
    Q --> R{Action}
    R -- envoi auto --> S[Envoyer dans la plage horaire du client]
    R -- relecture humaine --> T[Mettre en file de relecture]
    R -- escalade --> U[Transmettre à la conformité]
    R -- rejet --> V[Archiver]
    S --> W[Persister et écrire l'audit]
    T --> W
    U --> W
    V --> W
```

### 3.2 Les huit étapes de localisation

```mermaid
flowchart LR
    L1[1 verrouillage des termes] --> L2[2 unités] --> L3[3 devise] --> L4[4 dates]
    L4 --> L5[5 formule d'appel] --> L6[6 moment de la journée] --> L7[7 jours fériés] --> L8[8 longueur]
    L8 --> T["émettre localize_trace<br/>visible dans la console de relecture"]
```

Chaque étape est consignée dans `localize_trace`, afin qu'un relecteur puisse voir exactement quelles transformations ont été appliquées à un brouillon donné.

---

## 4. Séquence clé

```mermaid
sequenceDiagram
    participant B as Acheteur
    participant CH as Canal
    participant API as API
    participant AG as Agent
    participant LLM as Modèle
    participant GR as Garde-fous
    participant DB as Postgres
    participant R as Commercial
    participant UI as Console de relecture

    B->>CH: Demande (allemand, modèle + quantité + délai)
    CH->>API: Rappel de webhook
    API->>API: Vérifier la signature et l'idempotence
    API->>AG: Mettre en file
    AG->>DB: Charger le contexte du fil
    AG->>AG: Extraire, classer, décider la langue
    AG->>DB: Récupérer le devis et les certificats
    AG->>LLM: Générer dans la langue cible
    LLM-->>AG: Brouillon en allemand
    AG->>AG: Localiser en 8 étapes
    AG->>GR: Douze garde-fous
    GR-->>AG: Ensemble des déclenchements
    AG->>AG: Acheminer (un devis impose la relecture humaine)
    AG->>DB: Persister la décision et les événements de garde-fou
    AG->>UI: Ajouter à la file de relecture
    API-->>CH: Réponse enveloppée
    R->>UI: Ouvrir la file
    UI-->>R: Source, brouillon, ligne citée, écarts, garde-fous, trace
    R->>UI: Modifier et accepter
    UI->>DB: Écrire le retour (original, final, diff, motif)
    DB->>DB: Le brouillon modifié entre dans le few-shot, pondéré au-dessus de l'historique
```

---

## 5. Démarrage rapide

### 5.1 Prérequis

Python 3.11 ou 3.12, [`uv`](https://docs.astral.sh/uv/), Node.js 20, Docker.

### 5.2 Lancer le projet

```bash
docker compose up -d
cp .env.example .env
uv sync
uv run pytest -q
uv run uvicorn apps.api.main:app --port 8000
```

Dans un second terminal :

```bash
cd apps/console
npm install
npm run dev
```

Ouvrez `http://127.0.0.1:3000/review`. La file contient trois demandes de démonstration : un e-mail en allemand, une demande Alibaba en anglais et un message WhatsApp en portugais brésilien.

### 5.3 Test de bon fonctionnement

```bash
# one sample
uv run python -m eva_core.agent.run --sample docs/inbound_samples/de_email.json

# push the same Alibaba payload twice; the second returns {"duplicate": true}
uv run python -m eva_core.agent.run --sample docs/inbound_samples/en_alibaba.json

# evaluation gate (V2.0)
uv run python -m eva_evals.run --gate
```

### 5.4 Avant d'utiliser des données réelles

1. Placez les vrais `products.csv`, `quotes.csv`, `certifications.csv` et `glossary.csv` dans `data/seeds/` — **pas** dans `_synthetic`.
2. Préparez au moins trois demandes réelles désensibilisées dans `docs/inbound_samples/`.
3. Confirmez qu'au moins trois commerciaux participeront à la relecture humaine.
4. Parcourez la liste de contrôle de mise en production dans [`docs/实施计划.md`](docs/实施计划.md) §8.

> **Mode données de démonstration** : l'envoi automatique est forcé à l'arrêt dans le code, les lectures journalisent `[SYNTHETIC DATA]`, et les brouillons ne peuvent qu'entrer en relecture humaine. **Ne jamais utiliser ce mode pour un devis réel.**

---

## 6. Arborescence et volumes de données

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

**Volumes de données** : `data/` (corpus, persisté sur l'hôte), volumes Docker (données Postgres, persistance Redis). Cibles de sauvegarde et procédure de restauration : [`docs/PRD.md`](docs/PRD.md) §12.

---

## 7. Configuration

La source unique de vérité est [`docs/PRD.md`](docs/PRD.md) §26. Voici ceux que vous modifiez le plus :

| Paramètre | Valeur par défaut | Signification |
|---|---|---|
| `auto_send_enabled` | false | Interrupteur principal de l'envoi automatique ; forcé à l'arrêt en mode démonstration |
| `auto_send_min_confidence` | 0.85 | En dessous, la décision revient à un humain |
| `auto_send_whitelist_confidence` | 0.9 | Seuil de confiance de la liste blanche pour l'envoi automatique |
| `verified_languages` | 13 langues | Langues autorisées à l'envoi automatique |
| `prompt_version` | draft.j2@2026-12-02 | Estampille de version du prompt |
| `synthetic_data` | true | Mode démonstration ; force l'arrêt de l'envoi automatique |
| `im_send_hour_start` / `end` | 8 / 20 | Fenêtre d'envoi de la messagerie instantanée en heure locale du client |
| `guard_reject_max_retries` | 1 | Plafond de régénération après un déclenchement de garde-fou |
| `send_retry_max` | 3 | Nombre de tentatives d'envoi |

### 7.1 Ports des services

| Service | Port |
|---|---|
| API | 8000 |
| Console de relecture | 3000 |
| Base de données | 5432 |
| Cache | 6379 |

### 7.2 Métriques cibles V2.0

| Métrique | Cible |
|---|---|
| Temps de première réponse P50 | Moins de 3 minutes |
| Production de bout en bout d'un brouillon | P95 inférieur à 12 secondes |
| Génération du brouillon | P95 inférieur à 8 secondes |
| Taux de modification humaine | Moins de 30 % |
| Garde-fou non déclenché à tort | 0 (métrique stricte, une occurrence déclenche un retour arrière) |
| Garde-fou bloquant à tort | Moins de 8 % |
| Taux de mauvaise détection de langue | Moins de 1 % |
| Précision de détection du spam | Supérieure à 95 % |

---

## 8. Manuel d'exploitation

### 8.1 Commercial

| Je veux | Je fais |
|---|---|
| Voir les demandes du jour | Ouvrir la file de relecture ; le niveau A remonte en tête |
| Juger si un brouillon est exploitable | Lire les trois panneaux de droite : quelle ligne de devis a été citée, ce qui manque, quelle règle s'est déclenchée |
| Modifier un brouillon | Modifier sur place ; le texte source à gauche reste en place |
| Accepter et envoyer | Appuyer sur `A` ou cliquer sur le bouton — **un clic envoie, sans boîte de dialogue de confirmation** |
| Marquer comme spam | Appuyer sur `X` et choisir l'un des motifs de rejet fixes |
| Passer d'une demande à l'autre | `J` pour la suivante, `K` pour la précédente |

### 8.2 Responsable des ventes

| Je veux | Je fais |
|---|---|
| Voir l'ensemble | Tableau de bord ; une métrique affichant « données indisponibles » signifie que la collecte a échoué, pas que la valeur est zéro |
| Trouver où une demande est bloquée | Descendre depuis n'importe quelle métrique jusqu'à l'échantillon |
| Proposer une modification de règle | Soumettre une proposition ; elle passe par la relecture et un changement de version — les règles ne sont jamais modifiées en production |

### 8.3 Conformité

| Je veux | Je fais |
|---|---|
| Consulter les déclenchements de garde-fou | Page d'audit, filtrable par heure, règle et demande |
| Retracer un déclenchement | L'ouvrir pour voir le brouillon, les enregistrements cités et les phrases supprimées |
| Voir ce qui a déjà été envoyé | Journal d'envoi : heure, destinataire, conditions de liste blanche remplies, niveau de confiance |
| Arrêter l'envoi automatique | Basculer l'arrêt d'urgence par périmètre global, langue, pays ou commercial |

### 8.4 Administrateur

| Je veux | Je fais |
|---|---|
| Connecter un canal | Liaisons de canal ; les identifiants sont stockés comme références et ne sont jamais renvoyés |
| Arrêt d'urgence | Arrêt d'urgence ; les nouvelles demandes passent en relecture humaine sous 30 secondes |
| Revenir à une version de prompt antérieure | La table des versions de prompt permet un retour à n'importe quelle version historique |
| Lancer l'évaluation | La déclencher depuis la page d'administration ; un échec bloque la fusion |

---

## 9. Dépannage

| Symptôme | Cause probable | Action |
|---|---|---|
| Aucune demande n'arrive | Échec de signature, faux déclenchement d'idempotence ou identifiants de canal expirés | Consulter les rejets d'ingestion dans la page d'audit ; vérifier la liaison de canal |
| Le brouillon n'a pas de prix | Aucune ligne de devis correspondante, ou plusieurs correspondances | Lire le champ des écarts — **ne jamais saisir un prix à la main** ; compléter le tableau des devis ou demander au client |
| Le brouillon est dans la mauvaise langue | Mauvaise détection de la langue | Lire la trace de localisation ; si le taux d'erreur dépasse 1 %, ajouter des mots-clés |
| Les brouillons reviennent sans cesse en édition | Vérifier les trois principaux motifs de rejet | Corriger la première cause — une règle ou une entrée du corpus — au lieu d'ajouter des fonctionnalités |
| Tout finit en relecture humaine | Liste blanche trop stricte, ou arrêt d'urgence activé | Vérifier l'état de l'interrupteur et confirmer que la langue figure dans `verified_languages` |
| Toutes les métriques du tableau de bord affichent zéro | Échec de collecte | Les métriques manquantes sont étiquetées explicitement ; un 0 affiché est toujours un vrai 0 |
| Tous les envois échouent | Identifiants expirés, fenêtre d'envoi non ouverte, ou accumulation de messages en échec | Consulter la table des messages en échec ; noter que la messagerie instantanée n'envoie qu'entre 08:00 et 20:00 en heure locale |
| L'évaluation passe soudain au rouge | Conflit d'import du corpus ou modification d'une règle | Déterminer s'il s'agit d'un échec d'assertion ou d'une baisse de score — **ne jamais modifier le jeu d'évaluation pour le faire passer au vert** |
| Les données disparaissent après un redémarrage | Le dépôt en mémoire est toujours utilisé | Définir `EVA_REPOSITORY=postgres` pour écrire en base ; vérifier que la migration a été appliquée |

**Ordre de triage** : classer d'abord (ingestion / génération / règles / acheminement / stockage), puis agir. Deviner en traversant les couches fait perdre du temps.

---

## 10. Sécurité et permissions

- Chaque point d'accès refuse par défaut ; les permissions sont accordées par rôle (voir [`docs/API.md`](docs/API.md) §1.3).
- Les points d'accès d'ingestion s'authentifient par signature de canal ; le rôle d'auditeur en lecture seule ne peut voir ni le corps des brouillons ni les données personnelles des clients, et la liste des champs est réduite côté serveur plutôt que masquée dans le navigateur.
- Les secrets sont injectés uniquement depuis des variables d'environnement — jamais stockés, journalisés ni renvoyés dans les erreurs.
- Les e-mails des clients sont partiellement masqués dans les journaux ; les numéros de téléphone ne conservent que les quatre derniers chiffres.
- Les garde-fous sont fail-closed : **toute exception de règle est traitée comme un déclenchement**, car bloquer une fois de trop coûte moins cher que de laisser passer quelque chose.
- Si l'état de l'arrêt d'urgence ne peut pas être lu, il est considéré comme globalement désactivé. Ne rien envoyer vaut mieux qu'envoyer quelque chose de faux.

---

## 11. Sauvegarde et restauration

| Niveau | Données | RTO | RPO | Méthode |
|---|---|---|---|---|
| L1 critique | Devis, certifications, versions de règles, versions de prompts | 30 minutes | 15 minutes | Sauvegarde de base plus archivage WAL |
| L2 important | Demandes, brouillons, événements de garde-fou, journal d'envoi | 2 heures | 1 heure | Sauvegarde complète quotidienne plus WAL |
| L3 ordinaire | Retours, réserve de few-shot, enregistrements d'évaluation | 8 heures | 24 heures | Sauvegarde complète quotidienne |

> **Ne copiez pas le répertoire de la base de données comme sauvegarde.** L'état du WAL et des tampons partagés sera incohérent et la restauration sera silencieusement corrompue. Utilisez l'outillage de sauvegarde de la base elle-même, et vérifiez le nombre de lignes et la cohérence des citations après chaque restauration.

---

## 12. Cartographie de la documentation

| Document | À lire quand |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | Vous voulez savoir pourquoi ce projet existe, ce qu'il fait, où il se situe face aux concurrents et comment il est accepté |
| [`docs/实施计划.md`](docs/实施计划.md) | Vous voulez savoir quoi construire en premier, les dépendances, comment chaque jalon est franchi et la liste de contrôle du lancement |
| [`docs/API.md`](docs/API.md) | Vous intégrez le service, ou vous avez besoin des codes d'erreur et des points de permission |
| [`docs/CONTRACT.md`](docs/CONTRACT.md) | **Avant d'écrire du code** — règles de dépendance, invariants, exigences de test, liste de relecture |
| [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) | Vous voulez le rapport de test complet : périmètre, méthode, 256 cas, résultats de charge, les 20 défauts et les portes de mise en production |
| [`docs/RELEASE_NOTES_v2.0.2.md`](docs/RELEASE_NOTES_v2.0.2.md) | Vous voulez les notes de la version qui a fermé les huit portes : ce qui a changé, comment la déployer, ce qui bloque encore une mise en production réelle |
| [`docs/RELEASE_NOTES_v2.1.0.md`](docs/RELEASE_NOTES_v2.1.0.md) | Vous voulez les notes de la version qui a ajouté la persistance en base, le backpressure et le cache de graphe : ce qui change, comment déployer, et la sémantique 202/429 |
| [`docs/RELEASE_NOTES_v2.2.0.md`](docs/RELEASE_NOTES_v2.2.0.md) | Vous voulez les notes de la version qui a ajouté la chaîne d'intégration continue : ce qui change, le garde-fou contre les verts frauduleux, le vrai défaut de dépendance détecté par la CI, et les règles de protection de branche |
| [`scripts/check_docs_consistency.py`](scripts/check_docs_consistency.py) | Vous avez modifié un document et voulez prouver qu'il est toujours cohérent avec les autres |

---

## 13. État actuel

### 13.1 Périmètre de la mise à niveau

V2.0 couvre **24 améliorations** par rapport à la base, en quatre catégories : 5 bloquantes, 8 de capacité, 8 de qualité technique et 3 d'extension de capacité. Chaque élément a un responsable et une phase. La liste complète avec les preuves se trouve dans [`docs/PRD.md`](docs/PRD.md) §5.1.

### 13.2 Complétude des fonctionnalités

| Module | Statut | Remarques |
|---|---|---|
| Capture des canaux | Partiel | Alibaba est branché ; l'e-mail et WhatsApp arrivent en phase M2 |
| Extraction et recherche | Partiel | L'extraction par le modèle est codée en dur ; le niveau de compte et le niveau de prospect sont encore confondus |
| Génération | Squelette | Pour l'instant un gabarit figé ; V2.0 branche le modèle de la langue cible |
| Garde-fous | Majoritairement opérationnels | Douze règles implémentées et fail-closed ; la couverture de suppression des certifications doit être élargie |
| Localisation | Partiel | Le cadre en huit étapes existe ; la traduction des termes et la salutation selon le moment de la journée n'ont pas encore d'effet |
| Stockage | Double backend | `EVA_REPOSITORY` choisit mémoire ou Postgres ; v2.1.0 branche le chemin Postgres de bout en bout |
| Console de relecture | Opérationnelle | La file et le tableau de bord fonctionnent ; les métriques doivent encore devenir de vrais calculs |
| Évaluation | Squelette | Le contrôle actuel note avec des constantes ; V2.0 le reconstruit en une suite à trois couches |
| Autorisation | Aucune | V2.0 ajoute le modèle de permissions à cinq rôles |

### 13.3 Limites connus

1. **Données de démonstration** : chaque ligne fournie est fictive. Les prix, numéros de certificat et identifiants de certification sont illustratifs et ne doivent jamais servir à un devis réel.
2. **L'envoi automatique est désactivé par défaut** : c'est un choix de conception, pas un défaut.
3. **Les scores d'évaluation ne sont pas un critère de lancement** : les jeux synthétiques et rétro-générés optimisent face à une distribution réelle. Les rapports portent cet avertissement sur le premier écran.
4. **Le contexte multi-tour ne couvre qu'un seul fil** : l'historique client entre fils n'est pas encore agrégé.
5. **Le rôle d'auditeur en lecture seule ne peut pas voir le corps des brouillons** : c'est un contrôle d'accès délibéré, pas un bogue.
6. **Les portes de code sont fermées, mais ce n'est toujours pas un service de production** : la version v2.0.2 a corrigé les huit portes de mise en production (G-1~G-8) — chaque point d'accès métier est authentifié, la vérification de signature webhook est activée par défaut, les deux courses conditionsnelles sont closes, et la table de motifs d'injection couvre désormais 33 règles sur dix langues. La version v2.1.0 a ajouté les trois portes de montée en charge (G-9~G-11) : le graphe compilé est mis en cache au lieu d'être reconstruit à chaque message, le stockage peut persister vers Postgres, et un consommateur lent rencontre une file bornée au lieu de la faire grandir indéfiniment. La version v2.2.0 a ajouté la porte d'intégration continue (G-12) : chaque commit exécute trois contrôles — la porte documentaire, la suite de tests à trois niveaux sur un PostgreSQL réel, et la couverture — et une règle de branche empêche la fusion d'une exécution en échec. La suite est verte : 256 cas, 0 échec, 0 gap verrouillé. Ce qui bloque encore une mise en production réelle n'est plus la sécurité du code mais les entrées manquantes : huit décisions exigent des données métier et des identifiants réels (voir §14), et une seule dette technique subsiste (la dépendance de détection de langue de 241 Mo). Le travail P-3 a ajouté la porte d'hygiène au démarrage (G-13) : `on_event` a migré vers `lifespan` et le préchargement des échantillons est désormais désactivé par défaut. Le correctif D-20 a également rendu effectives toutes les variables d'environnement `EVA_*` documentées (G-14). Le travail P-6 a ajouté la porte des indicateurs de tableau de bord (G-15) : chaque indicateur fournit désormais une valeur cible et une valeur mesurée, et les indicateurs sans source de données renvoient null au lieu d'une chaîne codée en dur. Le travail P-5 a ajouté la porte de découplage de la confiance (G-16) : la confiance émise par le routeur n'est plus égale au seuil de la liste blanche, si bien que ce contrôle peut réellement rejeter. Le rapport complet est dans [`docs/TEST_REPORT.md`](docs/TEST_REPORT.md) ; traitez ce code comme une ossature durcie, pas comme un service de production.

### 13.4 Hors périmètre

Prospection de prospects, démarche proactive, séquences de relance automatisées, sites autonomes et URL par langue, circuits d'approbation des devis, contrats et paiements, conversion de devises, optimisation automatique des prompts.

---

## 14. Points en attente

Huit décisions nécessitent encore des informations extérieures à ce dépôt. Chacune bloque une phase précise, et **personne — humain ou modèle — ne doit inventer ces valeurs**.

| ID | Élément | Besoin de | Bloque |
|---|---|---|---|
| Q-01 | Tableaux réels désensibilisés de devis, de certifications, de produits et de glossaire | Business | Migration de données M0 et toute l'évaluation |
| Q-02 | Au moins trois demandes réelles désensibilisées en trois langues | Business | Le segment à distribution réelle de la suite d'évaluation |
| Q-03 | Confirmation écrite d'au moins trois commerciaux | Responsable des ventes | Déploiement de la phase 1 |
| Q-04 | Identifiants de canal (clé d'application Alibaba, IMAP de messagerie, secret d'application WhatsApp) | IT | Intégration des canaux M2 |
| Q-05 | Choix du service de modèle et plafond budgétaire mensuel | Responsable de la décision | Sélection technique et budget de ressources |
| Q-06 | Canal d'alerte (webhook WeCom ou DingTalk) | IT | Alertes FR-08 |
| Q-07 | Formats des numéros de certificat et règles de clé de contrôle | Conformité | Logique de suppression FR-03.7 |
| Q-08 | Champs marqués comme non vérifiés dans les 24 profils culturels de marché | Business | Activation des langues M3 |

---

## 15. Contribution et vérification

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

Le vérificateur de documentation exécute quatre couches : existence des références, alignement sémantique, cohérence numérique et unicité des numéros de section. C'est le même contrôle appliqué au jeu de documents de ce dépôt.

---

## 16. Langues

Ce README est le document maître en anglais. Les traductions se trouvent dans les fichiers voisins et restent synchronisées par le même contrôle de cohérence.

<p align="center">
  <a href="./README.md">Anglais</a> ·
  <a href="./README.zh-CN.md">Chinois simplifié</a> ·
  <a href="./README.zh-TW.md">Chinois traditionnel</a> ·
  <a href="./README.fr.md">Français</a> ·
  <a href="./README.es.md">Espagnol</a> ·
  <a href="./README.pt-BR.md">Portugais (BR)</a> ·
  <a href="./README.ar.md">Arabe</a> ·
  <a href="./README.de.md">Allemand</a>
</p>

---

## Licence

MIT pour le code et la documentation de ce dépôt. Les données de démonstration fournies sont synthétiques et n'ont aucune valeur commerciale réelle.
