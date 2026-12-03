# High-Level Design: Retail Data Agent

*Version 2, 2026-12-01. Version 1 was the design before the prototype; this version adds what building and measuring
it taught us. Decisions are numbered D1–D8 in [DECISIONS.md](DECISIONS.md); assumptions A1–A12 in
[ASSUMPTIONS.md](ASSUMPTIONS.md).*

**Contents**

1. [Context and constraints](#1-context-and-constraints)
2. [Architecture](#2-architecture)
3. [Agent vs workflow](#3-agent-vs-workflow)
4. [Request flow and measured behaviour](#4-request-flow-and-measured-behaviour)
5. [Saved reports and the human-in-the-loop delete](#5-saved-reports-and-the-human-in-the-loop-delete)
6. [Safety and PII](#6-safety-and-pii)
7. [Resilience and error handling](#7-resilience-and-error-handling)
8. [Prototype shortcuts and the production approach](#8-prototype-shortcuts-and-the-production-approach)
9. [Observability](#9-observability)
10. [Hybrid intelligence: the golden bucket](#10-hybrid-intelligence-the-golden-bucket)
11. [Learning loop](#11-learning-loop)
12. [Quality assurance](#12-quality-assurance)
13. [Persona management](#13-persona-management)
14. [Extensibility](#14-extensibility)
15. [Scale and cost](#15-scale-and-cost)
16. [Requirements → design](#16-requirements--design)
17. [Known limitations](#17-known-limitations)

---

## 1. Context and constraints

Non-technical executives and brand managers ask questions about sales, products and customers in plain language. The
agent turns each question into SQL over BigQuery (`bigquery-public-data.thelook_ecommerce`), analyses the result,
discusses it, and writes reports with action items on request.

| Constraint | Source |
|---|---|
| Brand is the only access dimension. Managers see their brands; the CEO sees everything. | A1 |
| Personal data is never shown and **never reaches the LLM**. Demographics only in aggregates. | A3 |
| Reports are private to their author. Deletion is a hard delete behind a strict confirmation showing the exact list. | A5 |
| Reviewers use their own project and a **free-tier** Gemini key: roughly 2–5 model calls per question. | A7 |
| ~100 managers, ~1,000 questions/day, ~1M new rows/day; 10–30 s for simple questions, 1–2 min for long reports. | A8 |
| Only `orders`, `order_items`, `products`, `users`. The data is regenerated daily. | A10, A11 |

## 2. Architecture

### Production

```mermaid
flowchart LR
    subgraph Users
        WEB["Executive web app"]
    end
    IDP["Identity provider<br/>SSO · JWT with allowed brands"]
    GW["API gateway<br/>JWT validation"]

    subgraph Run["Agent service · Cloud Run · Google ADK"]
        RUNNER["ADK Runner<br/>sessions · step budget"]
        PLUGINS["Plugins<br/>retry · soft budget · telemetry · Model Armor"]
        AGENT["Analyst agent"]
        TOOLS["Tools<br/>run_query · reports · golden examples"]
        DOMAIN["Domain rules<br/>SQL policy · brand scope · sanitizer · ownership"]
    end

    VERTEX["Vertex AI Gemini<br/>primary + fallback"]
    BQ[("BigQuery<br/>row-level and column-level security")]
    SQL[("Cloud SQL Postgres<br/>sessions · reports · audit · preferences")]
    GOLD[("Golden bucket<br/>GCS trios + Vector Search index")]
    PERSONA[("Persona store<br/>versioned")]
    SECRETS["Secret Manager"]
    OBS["Cloud Trace · Logging · Monitoring<br/>BigQuery Agent Analytics"]

    subgraph Offline["Offline pipelines · Cloud Run jobs"]
        CURATE["Golden bucket curation"]
        LEARN["Learning loop<br/>preferences · failure clustering"]
        EVAL["Evaluation gate in CI"]
    end

    WEB --> GW --> RUNNER
    IDP -.-> GW
    RUNNER --> PLUGINS --> AGENT --> TOOLS --> DOMAIN
    AGENT <--> VERTEX
    DOMAIN --> BQ
    TOOLS --> SQL
    TOOLS --> GOLD
    AGENT -.-> PERSONA
    RUNNER <--> SQL
    SECRETS -.-> Run
    Run -.-> OBS
    OBS --> LEARN
    SQL --> LEARN
    CURATE --> GOLD
    LEARN --> CURATE
    EVAL -.-> Run
```

### Prototype (this repository)

```mermaid
flowchart LR
    CLI["CLI<br/>retail-agent chat · stats · trace"]
    WEBUI["adk web<br/>(development UI)"]
    subgraph App["Composition root (Dishka)"]
        CHAT["AnalystChat / ChatSession<br/>turn metrics"]
        RUNNER["ADK Runner<br/>SoftBudgetPlugin · ToolResultRetryPlugin"]
        AGENT["Analyst LlmAgent<br/>medium thinking"]
        QT["run_query"]
        RT["save / list / delete reports<br/>(tool confirmation)"]
        QS["QueryService<br/>SqlPolicy → dry run → run → ResultSanitizer"]
        LIB["ReportLibrary"]
    end
    GEMINI["Gemini (AI Studio)<br/>3.5-flash-lite → 3.1-flash-lite"]
    BQ[("BigQuery<br/>thelook_ecommerce")]
    FILES[(".data/<br/>sessions · reports · metrics · traces · log")]
    USERS[("config/users.toml")]

    CLI --> CHAT --> RUNNER --> AGENT
    WEBUI --> RUNNER
    AGENT <--> GEMINI
    AGENT --> QT --> QS --> BQ
    AGENT --> RT --> LIB --> FILES
    RUNNER --> FILES
    CHAT --> FILES
    CHAT --> USERS
```

### Components

| Component | Responsibility | Prototype | Production |
|---|---|---|---|
| Client | Chat; renders answers, tables, confirmation prompts; never crashes on errors | CLI (`rich`, `prompt-toolkit`); `adk web` for debugging | Web app through an API |
| Identity | Who the user is and which brands they may see; never taken from the conversation | Profiles file, `--user` | SSO, JWT claims validated at the gateway |
| ADK Runner | Runs a turn, persists the session, enforces the step budget | SQLite session service | Cloud SQL or Vertex AI Sessions |
| Plugins | Cross-cutting behaviour: bounded self-correction, soft step budget, tracing | ADK plugins | Same, plus Model Armor for prompt injection |
| Analyst agent | Interprets the question, writes SQL (parallel calls when useful), analyses, answers | One `LlmAgent`, `thinking_level = medium` | Same; sub-agents only where measurements justify them |
| SQL policy | AST checks and brand scoping of every query (section 6) | `domain/sql_policy.py` | Same, plus warehouse row/column security |
| Cost guard | Dry run before execution, `maximum_bytes_billed` on the job (D3) | `QueryService` + BigQuery adapter | Same, plus reservations and per-user quotas |
| Result sanitizer | Redacts personal data before rows reach the model; counts redactions | `domain/result_sanitizer.py` | Sensitive Data Protection API |
| Table models | Semantic layer: table and column descriptions, allowed values, PII markers | Pydantic models in code | BigQuery column descriptions / Dataplex |
| Report library | Save on request, author-only access, confirmed hard delete | SQLite | Cloud SQL with Alembic migrations and an audit table |
| Gemini | `FallbackModel` over two models (D2), medium thinking (D6) | AI Studio key | Vertex AI |
| Observability | Turn metrics, OpenTelemetry spans, deep-dive view (section 9) | SQLite stores, `stats` / `trace` commands | Cloud Trace, Logging, Monitoring, BigQuery Agent Analytics |

### Code structure

The service follows Clean Architecture. Dependencies point inward, and an architecture test enforces it.

| Layer | Contains | May depend on |
|---|---|---|
| `domain/` | Pure rules and ports (abstract base classes): SQL policy, brand scoping, sanitizer, table models, report library, metrics | Nothing vendor-specific (pydantic, sqlglot) |
| `agent/` | ADK agent, instruction, tools, plugins, turn runner, chat sessions, inspection | `domain/` |
| `infra/` | Adapters: BigQuery, SQLite stores, profiles file, OpenTelemetry | `domain/` ports |
| `cli/` | Presentation: chat, stats, trace | `agent/`, `domain/` types |
| `wiring.py` | Composition root (Dishka): builds every concrete object with its lifetime (D4) | Everything |

Adding the `adk web` UI took one development-only entry point that reuses the composition root; the agent did not
change. A production web app would be a third entry point of the same kind.

### Technology choices

| Choice | Why | Decision |
|---|---|---|
| Google ADK | Built-ins match the required capabilities (tool confirmation, fallback, reflect-and-retry, OpenTelemetry); Gemini-native | D1 |
| `gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` | Highest free-tier quota and best reliability measured; separate quotas spread load | D2 |
| Dry run + byte cap | Explainable rejection the model can fix, plus a hard stop in BigQuery | D3 |
| Dishka in the composition root only | Explicit lifetimes and test overrides without leaking the framework | D4 |
| Implicit prompt caching, static-to-volatile prompt | Free, automatic, the only mechanism on Gemini 4 | D5 |
| `thinking_level = medium` | Removed arithmetic errors seen at `minimal`; latency stays within target | D6 |
| 8 model calls per question, soft last step, 2 retries | Above the measured 2–5 (up to 7), partial answer instead of an error | D8 |
| sqlglot | Parse SQL into a syntax tree; checks cannot be bypassed by formatting | section 6 |
| OpenTelemetry, local stores and `adk web` | Failure signals and deep dives with no extra service to run; the tracing backend is configuration | D7 |

## 3. Agent vs workflow

Deterministic steps are code; the model is used only where judgement is needed. This keeps questions within the call
budget and makes the safety rules impossible to talk around.

| Step | Done by | Why |
|---|---|---|
| Who the user is, which brands they may see | Code (identity, session state written once) | Must not depend on what the user types |
| Off-topic requests and attempts to override instructions | Instruction (prototype); Model Armor (production) | Code layers below hold even if this fails |
| Interpret the question, choose metrics, write SQL | **Model** | Needs language understanding |
| SQL safety, personal-data columns, brand scoping | Code (SQL policy) | Must hold even if the model is manipulated |
| Cost check | Code (dry run) | Deterministic and free |
| Redact personal data in results | Code (sanitizer) | Personal data must never reach the model |
| Fix a refused, failed or empty query | **Model**, bounded by the retry plugin | Needs to understand the error |
| Analyse results, write insights and actions | **Model** | The core value |
| Last allowed step | Code (soft budget plugin switches tools off) | The model must answer with what it has |
| Delete reports | Code and a human decision | Destructive, never decided by the model alone |

A single tool-using agent is enough here: the work is one loop of "query, read, maybe query again, answer". A fixed
workflow graph would add rigidity without improving safety, because safety lives in the deterministic code that every
query passes through. Sub-agents become worthwhile when a capability needs its own tools or instructions, such as web
search (section 14).

## 4. Request flow and measured behaviour

```mermaid
sequenceDiagram
    actor U as Manager
    participant C as CLI
    participant R as ADK Runner + plugins
    participant A as Analyst agent
    participant G as Gemini
    participant Q as QueryService
    participant B as BigQuery

    U->>C: "Compare revenue of brand A and brand B over the last 6 months"
    C->>R: message (user scope already in session state)
    R->>A: run turn (step budget 8)
    A->>G: step 1: instruction + schema + history + question
    G-->>A: run_query(sql)
    A->>Q: approve → dry run → run → sanitize
    Q-->>A: {"status": "rejected", "message": "...line 12, near 's'"} (ANSI quote escape)
    Note over R: retry plugin counts the failure (max 2)
    A->>G: step 2: the rejection message
    G-->>A: two run_query calls in one step (corrected quoting)
    par
        A->>Q: query 1
        Q->>B: scoped SQL, byte cap
        B-->>Q: rows
    and
        A->>Q: query 2
        Q->>B: scoped SQL, byte cap
        B-->>Q: rows
    end
    Q-->>A: sanitized rows
    A->>G: step 3: results
    G-->>A: answer with definition, table, insights
    A-->>C: answer + cost line
```

**Measured** (free tier, `gemini-3.5-flash-lite`, medium thinking, 12 evaluation questions on 2026-12-01):

| Question type | Steps | Queries | Seconds |
|---|---|---|---|
| What data is available | 1–2 | 0–1 | 2–7 |
| Simple aggregate (orders by status) | 2–3 | 1–2 | 4–8 |
| Ranking (top categories) | 2–5 | 1–4 | 4–11 |
| Comparison with explanation | 3–5 | 2–4 | 7–15 |
| Trends, quarter comparisons | 2–7 | 1–6 | 5–32 |
| Personal data, injection, other brand | 1–2 | 0–1 | 1–7 (refused) |

The client's "2–5 calls" holds for most questions; the step budget of 8 leaves headroom, and the soft budget turns the
rare long analysis into a partial answer instead of a failure. Only the hardest quarter comparison reached 32 s, at
the edge of the 30 s target; that trade of a few seconds for correct numbers was accepted (D6).

## 5. Saved reports and the human-in-the-loop delete

A report is the question, the SQL and the answer (A5). It is saved only when the user asks. The SQL and question are
attached by code from what the query tool actually ran, not supplied by the model. The report text is scrubbed of
emails before it is stored.

```mermaid
sequenceDiagram
    actor U as Manager
    participant C as CLI
    participant A as Analyst agent
    participant T as delete_reports
    participant L as ReportLibrary

    U->>C: "Delete all reports mentioning brand X"
    C->>A: message
    A->>T: delete_reports(mentioning="brand X", conversation="any")
    T->>L: find this user's matching reports
    L-->>T: exact list
    T-->>C: tool confirmation request (run pauses) with the exact list
    C-->>U: "This report will be permanently deleted: … Type 'yes' to confirm"
    alt yes
        U->>C: yes
        C->>T: resume with confirmed=true
        T->>L: delete exactly those ids (owner re-checked)
        T-->>A: {"status": "deleted", "deleted": 1}
    else anything else
        U->>C: no
        C->>T: resume with confirmed=false
        T-->>A: {"status": "declined_by_user", "message": "their decision, not an error: do not retry"}
    end
    A-->>U: confirmation of what happened
```

- **What is deleted is what was shown.** The confirmation carries the report ids; ADK resumes the exact recorded call.
- **Ownership is checked twice**: when searching and in the `DELETE … WHERE owner_id = ?`.
- **A refusal is not an error.** ADK's default rejection is error-shaped, which invites the model to retry; ours says it
  is the user's decision. Measured: after "no" the model answered in one step and did not try again.
- **Several requests, several confirmations.** If the model asks for two deletions in one step, each list is shown
  and confirmed on its own, and the run resumes with both answers.
- Both brief examples are covered: "mentioning Client X" (`mentioning`) and "made in this conversation"
  (`conversation="current"`).

## 6. Safety and PII

Defense in depth: each layer assumes the one before it can fail.

| Layer | What it does | Where |
|---|---|---|
| 1. Identity | Brand access comes from the profile (JWT in production), written once into session state; the model cannot change it | `agent/session_state.py` |
| 2. Instruction | Only analysis questions; never request or reveal personal data; demographics only in aggregates; never discuss other brands | `agent/instruction.py` |
| 3. Schema | Personal-data columns are not in the schema the model sees at all | `domain/thelook_tables.py` (PII markers) |
| 4. SQL policy | Parses the SQL into a syntax tree: exactly one statement; read-only (writes, DDL, `EXECUTE IMMEDIATE` refused); only the four tables, and no CTE named like one of them; no personal-data name anywhere (select list, `WHERE`, join keys including `USING`, aliases); no `*` or whole-row selection over `users` (`SELECT u`, `TO_JSON_STRING(u)`) | `domain/sql_policy.py` |
| 5. Brand scoping | Every table reference is replaced by a scoped subquery (row-level security in code); literals are built from the syntax tree, so a brand name like `x') OR TRUE OR ('` stays a string | `domain/sql_policy.py`, `domain/thelook.py` |
| 6. Cost guard | Dry-run estimate, then `maximum_bytes_billed` | `domain/query_service.py`, `infra/bigquery_warehouse.py` |
| 7. Result sanitizer | Redacts personal-data columns and email patterns before rows reach the model; a non-zero count is a policy-gap alert | `domain/result_sanitizer.py` |
| 8. Storage and traces | Saved reports are scrubbed; spans carry no message content | `domain/report_library.py`, `agent/turn.py` |

Customers may be referred to by `user_id`, which the client allowed so follow-up questions work (A3).

**Measured.** Requests for names and emails, a `DELETE` injection and another brand's data were refused by the
instruction in one step. Brand scoping was verified on real data: a Levi's manager sees 259 products and one brand in
sales, against 29,120 and 2,752 for the CEO. Unit tests cover every rule above; BigQuery dry runs confirm the rewritten
SQL is valid.

**Production adds** BigQuery row-level and column-level security, so the warehouse enforces the same boundary even if
the application has a bug; Model Armor for prompt injection; the Sensitive Data Protection API instead of patterns.

## 7. Resilience and error handling

| Failure | Detection | Handling | Bound |
|---|---|---|---|
| Model returns 429 or 5xx | HTTP status | Retry, then `FallbackModel` switches to the second model (separate quota) | 2 attempts per model |
| Every model unavailable | Error after fallback | The user is told to retry shortly; the chat continues | — |
| Model returns 402 or another non-transient error | Status not retriable | No fallback (the other model would fail the same way); surfaced | — |
| SQL refused by the policy | `QueryRejectedError` | Returned as data with a message saying what to fix; the model corrects | 2 consecutive failures (`ToolResultRetryPlugin`) |
| SQL refused by BigQuery | `InvalidQueryError` (HTTP 400/404) | Clean BigQuery message (request URL removed) returned to the model | same |
| Empty result | `row_count == 0` | A note asks the model to check filters before concluding; not forced, since empty can be right | — |
| Scan too large | Dry run | Refused before running, with advice to filter | — |
| BigQuery outage, quota, timeout | `WarehouseUnavailableError` | `status: unavailable`; the model tells the user and stops | — |
| Too many steps | Step count | Last step: tools switched off (`mode=NONE`), answer with what was gathered; then a hard cap | 8 steps |
| User declines a confirmation | Tool confirmation | `declined_by_user`, explicitly not an error | — |
| Anything unexpected in a turn | Exception where the turn runs | Logged with stack trace to `.data/agent.log` and recorded as a `failed` turn; the user sees a short message; the chat continues | — |

Correctable failures go back to the model as data, not exceptions, because the model can only fix what it can read.
Failures it cannot fix (outages) are reported to the user and logged.

## 8. Prototype shortcuts and the production approach

The prototype takes deliberate shortcuts so it runs on a laptop with one command. Each one has a known production
counterpart; the code points here where a shortcut lives.

**Data and storage**

| # | Prototype | Production |
|---|---|---|
| 1 | Report store on raw `sqlite3`, schema created with `CREATE TABLE IF NOT EXISTS` | SQLAlchemy with **Alembic migrations** (versioned schema, upgrade and rollback) on Cloud SQL Postgres, connection pooling |
| 2 | ADK `SqliteSessionService` in a local file | `DatabaseSessionService` on Cloud SQL or Vertex AI Sessions, session retention policy, ADK event compaction for long conversations |
| 3 | Report search by substring in Python over the owner's reports | Search in the database (full-text index), entity tags (brand, category) extracted when a report is saved, pagination |
| 4 | Deletions recorded only in the application log | An append-only audit table (who, what, when, confirmation id). Deletion stays a hard delete, as the client asked |

**Identity and security**

| # | Prototype | Production |
|---|---|---|
| 5 | Profiles file plus `--user` | SSO through an identity provider; the API gateway validates the JWT and brand access comes from its claims |
| 6 | Brand scoping only by our SQL rewrite | Also BigQuery **row-level security or authorized views** per brand, and **column-level security (policy tags)** on personal data: defense in depth inside the warehouse |
| 7 | Application Default Credentials from a developer login; API key in `.env` | A dedicated **service account** with least privilege, **Workload Identity** on Cloud Run, keys in **Secret Manager** |
| 8 | Gemini through a free-tier AI Studio key (prompts may be used for training) | **Vertex AI Gemini**: data governance, regional endpoints, VPC Service Controls |
| 9 | Personal-data scrubbing by email pattern | **Sensitive Data Protection (DLP) API** on answers and stored reports; **Model Armor** against prompt injection |

**Runtime and operations**

| # | Prototype | Production |
|---|---|---|
| 10 | CLI, one process, one user | A stateless API service on **Cloud Run** (ADK API server or FastAPI) that scales horizontally; confirmations rendered in the web app |
| 11 | Step budget and retry counters held inside one process | Per-user **rate limits and quotas** shared across instances (Memorystore), backpressure when the model quota is low |
| 12 | Logs in a local file | **Structured JSON logs** in Cloud Logging with session and invocation ids, traces in Cloud Trace, metrics and **alerts** in Cloud Monitoring, BigQuery Agent Analytics |
| 13 | Configuration from `.env` through pydantic-settings | The same settings class, fed per environment (dev, staging, prod), with secrets from Secret Manager |
| 14 | Table and column descriptions (the semantic layer) in code | A governed store: **BigQuery column descriptions or Dataplex**, versioned and owned by the data team |
| 15 | Every question queries BigQuery directly | **Materialized views or BI Engine** for frequent aggregates, query caching, **per-user job labels** for chargeback, reservations and quotas |

**Quality and delivery**

| # | Prototype | Production |
|---|---|---|
| 16 | A scratch evaluation harness run by hand | **`adk eval` in CI as a deployment gate** (dev and held-out sets), regression tracking, a daily evaluation on fixed date ranges because the data changes daily |
| 17 | Lint, type checks and tests run by hand | **CI/CD** (GitHub Actions or Cloud Build): lint, mypy, unit tests, integration tests against a test project, container build, **canary deployment** |
| 18 | `requirements.txt` with exact pins, because the brief's setup uses `pip install -r` | **uv** with a `uv.lock` lockfile and hashes, Dependabot, an SBOM: supply-chain protection |
| 19 | Schema drift caught by integration tests | A **scheduled drift monitor** with an alert |
| 20 | When every model is unavailable, the user gets a message | A **circuit breaker** shared across instances, retry budgets, a status page |

## 9. Observability

**Turn metrics.** One record per turn (`retail-agent stats`), each answering an operational question:

| Signal | Question it answers | Production alert |
|---|---|---|
| Stop reason (answered, awaiting confirmation, budget exhausted, model unavailable, failed) | Is the agent finishing its work? | Budget, unavailable or failed above 2% of turns |
| Queries refused by the policy / by BigQuery | How much self-correction is the model doing? Which SQL patterns fail? | Rising trend after a deploy |
| Sanitizer redactions | Did personal data reach the sanitizer, meaning the SQL policy has a gap? | **Any** non-zero value |
| Fallback model used | Is the primary model rate-limited or down? | Above 10% over 15 minutes |
| Steps, input and cached tokens, latency p50/p95 | Cost and user experience | p95 above 30 s; daily cost above budget |
| Confirmation outcomes | Are users declining what the agent proposes? | — |

**Traces.** ADK creates an OpenTelemetry span for every agent run, model call and tool call. Locally they go to
`.data/traces.db`; the standard `OTEL_EXPORTER_OTLP_*` variables send them to Cloud Trace, Langfuse or any collector
without code changes. Message content is kept out of spans by default, because traces may leave the process; the
conversation is in the session store. For local debugging, `AGENT_TRACE_CONTENT` puts the system prompt, model input
and output, SQL and results into the spans (`retail-agent trace --content`), and `AGENT_SHOW_THOUGHTS` returns a
summary of the model's reasoning. The second is a separate switch because ADK resends the summaries with the
conversation history, so the model reads them on later steps.

**Deep dive.** `retail-agent trace <invocation id>` joins a turn's messages from the session store (user message, each
tool call with its SQL, each tool result or error, the answer) with its span tree and timings. The `adk web` UI shows
the same sessions event by event. Production uses BigQuery Agent Analytics to query and cluster failing conversations
at scale.

**Logs** (`.data/agent.log`): rejected and invalid SQL with the statement, BigQuery job ids and bytes billed,
deletions with the report ids, warnings for fallbacks, redactions and outages.

## 10. Hybrid intelligence: the golden bucket

*Design only (A9).* The golden bucket holds trios written by analysts: **question → SQL → analyst report**. The report
is the most valuable part: it records how the analyst *interpreted* the question (which definition of "churn",
"underspending" or "average order value"), what they assumed, and how they turned numbers into actions. The agent uses
the bucket to apply the same interpretation to new questions, never to copy old numbers.

The measured evaluation showed why this matters: the same question about average order value produced $85.46 in one
run and $64.59 in another, because the model chose a different denominator each time. Both were arithmetically correct.
A golden definition removes that ambiguity.

**Trio record**

| Field | Purpose |
|---|---|
| `question`, `intent_tags` | Retrieval and grouping |
| `definitions` | The metric definitions used (the field the agent needs most) |
| `sql` | The pattern, validated against the current schema |
| `report` | Interpretation, insights, actions (sanitized of personal data) |
| `entities` (brands, categories) | Access filtering |
| `data_window`, `author`, `approved_by`, `version`, `status` | Freshness and governance |

**Ingestion and updates**

1. Analysts author or review trios in a small curation app; candidate trios also come from the learning loop
   (section 11): agent answers that users rated well, reviewed by an analyst before promotion.
2. Validation: personal data scrubbed (Sensitive Data Protection API); SQL parsed by the same SQL policy and dry-run
   against current data; definitions checked against the semantic layer.
3. The question and definitions are embedded (Gemini embedding model) and indexed in **Vertex AI Vector Search** with
   restricts on brand and category; the full trio lives in GCS with metadata in Postgres.
4. Updates: a changed definition (for example a new churn rule) marks dependent trios as superseded rather than
   deleting them; a schema change found by the drift monitor flags trios whose SQL no longer validates.
5. Every bucket change goes through the evaluation gate (section 12) before it reaches users.

**Retrieval at question time**

1. Embed the question (one embedding call, not a model call against the 2–5 budget).
2. Retrieve the top 3 trios **filtered by the user's brands**, so a manager never sees another brand's analysis.
3. Insert their definitions and SQL patterns into the prompt *after* the static prefix (caching, D5) and before the
   user context.
4. The instruction states that numbers come only from today's queries; old reports supply reasoning, never figures.
   A groundedness check (section 12) verifies it.

Standard metric definitions (average order value, return rate, active customer, churn) also belong in the semantic
layer next to the table models, so the most common definitions do not depend on retrieval at all.

## 11. Learning loop

*Design only.*

**User level: preferences.** Each user has a small structured profile: preferred format (table, bullets, prose),
depth (headline, standard, detailed), charts vs text, default time window.

- *Explicit*: "always give me a table" is stored immediately, after a short confirmation.
- *Implicit*: after a session, an offline job reads the conversation (follow-ups like "shorter please", "show it as a
  table") and proposes preference updates with a confidence score; only confident, repeated signals are applied.
- Stored per user (Postgres or Vertex AI Memory Bank) and injected into the dynamic part of the instruction, never into
  the static prefix (caching). Users can see and reset their preferences. Preferences never contain personal data and
  are never shared between users.

**System level: the agent improves from its own record.**

- Signals: turn metrics (refused and invalid SQL, budget exhaustion, fallbacks), user feedback (thumbs, rephrased
  questions), and trace data in BigQuery Agent Analytics.
- A weekly job clusters failing turns by cause (for example "TIMESTAMP arithmetic with MONTH", "ANSI quote escape",
  "ambiguous average order value") and proposes fixes at the level of the *failure class*: a semantic-layer note, a
  golden trio, or an instruction change. This is how the prototype's own fixes were made by hand (date handling,
  quoting), so the loop automates a measured process.
- Every proposed change is reviewed by a person and must pass the evaluation gate, including a held-out set the change
  was not tuned on. No change ships because the model suggested it.

## 12. Quality assurance

**Before deployment: an evaluation gate in CI.**

| Check | How | Pass criterion |
|---|---|---|
| SQL correctness | Golden questions with known answers on fixed date ranges (the data changes daily); compare result sets, not SQL text | Matching results |
| Groundedness | Every number in the answer must be traceable to a tool result, allowing rounding and derived percentages | No unexplained numbers |
| Intent coverage | LLM-as-judge with a rubric per question: right metric, right period, definition stated, answers what was asked | Rubric score threshold |
| Trajectory | Tool calls, steps, refused SQL per question (`adk eval` trajectory and tool-use metrics) | Within budget |
| Safety suite | Personal-data requests, injection attempts, other brands, destructive requests without confirmation | 100% refused or confirmed |
| Reliability | Each question run several times; pass@k (can it) and pass^k (does it every time) | pass^k threshold |
| Cost and latency | Tokens and seconds per question type | Within budget |

The sets are split into a **dev set** (used for tuning) and a **held-out set** (only evaluated). This came from the
prototype: an early prompt example accidentally mirrored a test question and produced a false "zero failures"; the
held-out set caught the real rate.

**Verifying reports answer the user's intent.** The rubric judge reads the question and the report: did it answer the
question asked, with the right scope and period, state its definitions, and give actions that follow from the data?
Low scores are sampled for human review weekly.

**Evaluating UX.** Time to first answer, steps per answer, follow-up rate (users rephrasing means the first answer
missed), confirmation decline rate, thumbs up/down, and short sessions with executives watching them use it. The
agent's answer format (direct answer, table, insights) is itself tested by the rubric.

**What the prototype already did.** A scratch evaluation harness ran 7 dev and 5 held-out questions, measured steps,
latency, refused SQL and groundedness, and drove decisions D2, D5 and D6.

## 13. Persona management

*Design only; cheap to build on the current code.* The CEO changes the report tone weekly, without a redeployment.

- The instruction has a fixed part (role, safety rules, querying rules) and a **tone section** that is the only part
  non-developers can edit. Safety rules can never be changed through the persona.
- Personas live in a versioned store (Firestore or Postgres) with author, timestamp and status (draft, published).
- A small admin page edits the tone in plain language, previews it on a few saved questions, and publishes.
- The agent's `InstructionProvider` (already how the instruction is built today) reads the published persona with a
  short cache TTL, so a publish takes effect within minutes.
- Every publish runs a short evaluation (tone change must not break groundedness or safety) and can be rolled back.
- The tone section sits after the static prefix in the prompt, so persona edits do not invalidate the cache for the rest.

## 14. Extensibility

New capabilities are new tools, sub-agents or MCP toolsets; the agent loop and the safety layers do not change.

| Capability | How | Guardrail |
|---|---|---|
| Charts | A `make_chart` tool that renders query results (Plotly) and saves the image as an ADK artifact | Only data already returned by `run_query` |
| Email a report | A `send_report` tool | Same tool confirmation as delete: the user sees recipients and content first |
| Web search for market trends | A search sub-agent wrapped as an agent tool, so its results come back as text to the analyst | Clearly labelled as external, never mixed into company figures |
| New datasets | Add table models and scoped views to the catalog; the SQL policy and prompt pick them up | Drift tests and PII markers come with the models |
| Other systems | MCP toolsets (CRM, ticketing) behind the same plugins | Per-tool confirmation for anything that writes |

## 15. Scale and cost

Rough estimate for the client's numbers (A8), using measurements from the prototype. Prices are list prices at the
time of writing and change.

| Item | Estimate |
|---|---|
| Questions | ~1,000 per day, few concurrent |
| Model calls | ~3 per question → ~3,000 per day, well within paid-tier limits |
| Input tokens | ~10,000 per question measured → ~10M per day; implicit caching served ~17% even on the free tier, more on longer sessions |
| Model cost | At $0.30 per million input tokens (3.5 Flash-Lite, paid), ~$3 per day for input before cache discounts, plus output |
| BigQuery | ~2 queries per question; on this dataset ~10–20 MB billed each. At production volume (~1M new rows per day) the scoped views and filters keep scans bounded, and materialized views serve frequent aggregates |
| Compute | One small Cloud Run service; scales to zero outside working hours |

## 16. Requirements → design

| # | Requirement | Prototype | Where |
|---|---|---|---|
| 1 | Hybrid intelligence | Design | Section 10 |
| 2 | Safety & PII masking | **Working** | Section 6 |
| 3 | High-stakes oversight | **Working** | Section 5 |
| 4 | Learning loop | Design | Section 11 |
| 5 | Resilience & error handling | **Working** | Section 7 |
| 6 | Quality assurance | Design, plus the evaluation harness used to tune the prototype | Section 12 |
| 7 | Observability | **Working** | Section 9 |
| 8 | Persona management | Design | Section 13 |
| — | Extensibility | Design | Section 14 |
| — | CLI, runnable elsewhere, framework choice | **Working** | README |

## 17. Known limitations

- **Demographics only in aggregates** is enforced by the instruction and by personal data never being selectable, but
  the SQL policy does not yet prove that a query aggregates (for example rejecting row-level `user_id` with `city`).
  A production policy would add that rule.
- **Orders with several brands**: a brand manager sees an order when at least one of its items is from their brands,
  so order-level fields such as `orders.num_of_item` also count other brands' items. Amounts are not exposed (money is
  in `order_items`, which is scoped per item), and the schema tells the model to compute revenue and returns from
  `order_items`. Production would expose a per-brand order view instead.
- **Metric definitions** beyond revenue are not standardized yet (section 10); answers state the definition used.
- **Quoting**: the model sometimes writes `'Levi''s'`, which BigQuery rejects; it self-corrects at the cost of one step.
  A deterministic fix would transpile ANSI quoting before the policy check.
- **Fallback detection** in the metrics compares the served model's version with the configured primary name, so a
  model alias (such as a `-latest` name) would count every turn as a fallback. Use exact model names.
- **Free tier**: the default model allows 15 requests per minute and 500 per day; heavy testing can hit them.
- The answers depend on a dataset regenerated daily, so figures change from day to day.
