# High-Level Design: Retail Data Agent

*Draft v1, 2026-12-01. Numbers marked **(to measure)** will be filled in from the walking skeleton.*

## 1. Context

Non-technical executives and brand managers ask questions about sales and customers in plain language. The agent
turns each question into SQL over BigQuery (`thelook_ecommerce`), analyses the result, discusses it, and writes
reports with action items on request.

**Constraints that shape the design** (confirmed with the client, see `ASSUMPTIONS.md`):

| Constraint | Source |
|---|---|
| Brand is the only access dimension. Managers see their brands only; the CEO sees everything. | A1 |
| PII is never shown, and **never reaches the LLM**. | A3 |
| Reports are private to their author. Deletion is a hard delete behind a strict confirmation. | A5 |
| Reviewers run it with a free-tier Gemini key, so roughly 2–5 LLM calls per question. | A7 |
| ~100 managers, ~1,000 questions/day, ~1M new rows/day. Answers in 10–30 s, reports in 1–2 min. | A8 |

## 2. Architecture

```mermaid
flowchart LR
    subgraph Clients
        CLI["CLI chat<br/>(prototype)"]
        WEB["Exec web app<br/>(production)"]
    end

    IDP["Identity provider<br/>JWT with allowed brands"]

    subgraph AgentService["Agent service · Cloud Run · Google ADK"]
        RUNNER["ADK Runner<br/>session · call budget"]
        PLUGINS["Plugins<br/>input guard · reflect-and-retry · telemetry"]
        AGENT["Analyst agent<br/>LlmAgent"]
        subgraph Tools
            QT["run_query"]
            ST["describe_schema"]
            RT["save / list / delete reports"]
            GT["find_golden_examples<br/>(design)"]
        end
        subgraph Domain["Domain rules · pure Python"]
            SQLP["SQL policy<br/>SELECT only · table allowlist<br/>PII column block · brand filter"]
            COST["Cost guard<br/>dry run · byte cap"]
            MASK["Result sanitizer<br/>PII masking · pseudonymous IDs"]
            OWN["Report ownership"]
        end
    end

    GEMINI["Gemini<br/>primary + fallback model"]
    BQ[("BigQuery<br/>thelook_ecommerce<br/>read-only")]
    SESS[("Session store")]
    REP[("Report store")]
    GOLD[("Golden bucket<br/>trios + vector index")]
    MEM[("User preferences")]
    PERSONA[("Persona config<br/>versioned")]
    OBS["Traces and metrics<br/>Cloud Trace · BigQuery analytics"]

    CLI --> RUNNER
    WEB --> IDP --> RUNNER
    RUNNER --> PLUGINS --> AGENT
    AGENT <--> GEMINI
    AGENT --> QT & ST & RT & GT
    QT --> SQLP --> COST --> BQ
    BQ --> MASK --> AGENT
    RT --> OWN --> REP
    GT --> GOLD
    RUNNER <--> SESS
    AGENT -.-> MEM
    AGENT -.-> PERSONA
    RUNNER -.-> OBS
```

Dashed lines are design-only in the prototype.

### Components

| Component | Responsibility | Prototype | Production |
|---|---|---|---|
| CLI | Chat loop. Renders answers, tables and confirmation prompts. Never crashes on errors. | `rich` + `prompt-toolkit` | Web app via an API |
| Identity | Supplies the user and allowed brands. The agent never takes scope from the conversation. | Local profiles file, `--user` | JWT from the IdP, verified at the API |
| ADK Runner | Runs the agent turn, persists the session, enforces the LLM call cap. | `SqliteSessionService` | Cloud Run, Cloud SQL Postgres |
| Plugins | Cross-cutting guards in one place: input classification, tool error reflection, tracing. | ADK plugins | Same, plus Model Armor |
| Analyst agent | Plans, calls tools (in parallel when possible), analyses, writes the answer. | One `LlmAgent` | Same; sub-agents only if measurements justify it |
| SQL policy | Parses SQL into an AST (sqlglot). Allows only `SELECT` on the 4 tables, rejects PII columns, injects the brand filter, enforces a row limit. | Domain module | Same |
| Cost guard | BigQuery dry run before execution, then `maximum_bytes_billed` on the job (D3). | Domain + infra | Same |
| Result sanitizer | Masks PII and replaces customer identifiers with salted hashes **before rows reach the LLM**. Row-level demographics are allowed only in aggregates. | Domain module | Same |
| Report store | Saves reports on request, scoped to the author. Finds reports by entity or conversation, hard-deletes after confirmation. | SQLite | Cloud SQL Postgres |
| Gemini | `FallbackModel`: `gemini-3.5-flash-lite` → `gemini-3.1-flash-lite` (D2). | AI Studio key | Vertex AI (no training on prompts, regional) |
| Observability | OpenTelemetry spans for every model and tool call, plus agent metrics. | Local trace store, `adk web` | Cloud Trace, BigQuery Agent Analytics, alerts |

### Code structure

The service follows Clean Architecture. Dependencies point inward:

| Layer | Contains | Depends on |
|---|---|---|
| `domain/` | Pure rules: SQL policy, PII policy, report ownership, user scope. Ports as abstract base classes. | Nothing (no SDKs) |
| `agent/` | ADK agent, tools, plugins, prompts. Thin: delegates decisions to the domain. | `domain/` |
| `infra/` | Adapters: BigQuery, Gemini, report store, trace store. The only place vendor SDKs live. | `domain/` ports |
| `cli/` | Chat loop and rendering. | `agent/` |
| `wiring.py` | Composition root (Dishka): builds every concrete object with its lifetime and plugs it in. The only module that imports the DI framework. | Everything |

## 3. Agent vs workflow

Deterministic steps are code; the LLM is used only where judgement is needed. This keeps each question within the
call budget and makes the safety rules impossible to talk around.

| Step | Done by | Why |
|---|---|---|
| Who the user is, which brands they may see | Code (identity) | Must not depend on what the user types |
| Is this an analysis question? Prompt injection? | Plugin (rules + cheap model call if needed) | Runs before the main agent |
| Interpret the question, choose metrics, write SQL | **LLM** | Needs language understanding |
| SQL safety, PII columns, brand filter, row limit | Code (SQL policy) | Must hold even if the LLM is manipulated |
| Cost check | Code (dry run) | Deterministic and free |
| PII masking of results | Code (sanitizer) | PII must never reach the LLM |
| Fix a failed or empty query | **LLM**, bounded by the retry plugin | Needs to understand the error |
| Analyse results, write insights and actions | **LLM** | The core value |
| Delete reports | Code + human confirmation | Destructive, so never decided by the LLM alone |

## 4. Request flow: an analysis question

```mermaid
sequenceDiagram
    actor U as Manager
    participant C as CLI
    participant R as ADK Runner
    participant A as Analyst agent
    participant G as Gemini
    participant P as SQL policy + cost guard
    participant B as BigQuery
    participant S as Sanitizer

    U->>C: "Why is brand X underperforming in Texas vs California?"
    C->>R: message + user scope (brands)
    R->>A: run turn (call budget N)
    A->>G: LLM call 1: question + schema + scope + persona
    G-->>A: 2 parallel run_query calls
    par Texas
        A->>P: SQL #1
        P->>B: dry run, then query with brand filter and byte cap
        B-->>S: rows
        S-->>A: masked aggregates
    and California
        A->>P: SQL #2
        P->>B: dry run, then query
        B-->>S: rows
        S-->>A: masked aggregates
    end
    A->>G: LLM call 2: results to analyse
    G-->>A: answer with insights + revenue definition used
    A-->>C: answer
    C-->>U: rendered answer
```

If the policy rejects the SQL, BigQuery returns a syntax error, or the result is empty, the error goes back to the
model as a reflection message and the model gets a bounded number of retries (each retry is one LLM call). When the
budget is spent, the agent answers with what it has and says what it could not do.

## 5. Destructive flow: deleting reports

```mermaid
sequenceDiagram
    actor U as Manager
    participant C as CLI
    participant A as Analyst agent
    participant T as delete_reports tool
    participant O as Report ownership
    participant D as Report store

    U->>C: "Delete all reports mentioning Brand X"
    C->>A: message
    A->>T: delete_reports(entity="Brand X")
    T->>O: find matching reports owned by this user
    O->>D: query by owner + entity
    D-->>T: exact list of report ids and titles
    T-->>C: confirmation request (ADK tool confirmation) with the exact list
    C-->>U: "These 3 reports will be permanently deleted: ... Type yes to confirm"
    U->>C: yes
    C->>T: confirmation response
    T->>D: hard delete exactly those ids, owner re-checked
    T-->>A: deleted 3
    A-->>U: confirmation of what was deleted
```

- The list the user approves is the list that gets deleted. ADK re-runs the exact recorded call, and the tool
  deletes by id, not by re-running the search.
- Ownership is checked in code at search time and again at delete time.
- Anything other than an explicit yes cancels. The conversation continues normally either way.

## 6. Where data lives

| Data | Prototype | Production | Contains PII? |
|---|---|---|---|
| Transaction data | BigQuery public dataset (read-only) | BigQuery, read-only service account | Yes (`users`); blocked by SQL policy |
| Conversation sessions | SQLite file | Cloud SQL Postgres or Vertex AI Sessions | No: masked before it enters the session |
| Saved reports | SQLite file | Cloud SQL Postgres | No |
| User → brands mapping | Local profiles file | IdP claims (JWT) | No |
| Traces | Local store | Cloud Trace + BigQuery Agent Analytics | No: content capture is masked or off |
| Golden bucket | (design) | GCS for trios, Vertex AI Vector Search or pgvector for the index | Sanitized on ingestion |
| User preferences | (design) | Postgres table or Vertex AI Memory Bank | No |
| Persona instructions | Local file, read at run time | Versioned config store with audit and rollback | No |
| Secrets | `.env` (gitignored) | Secret Manager | — |

## 7. Requirements → design

| # | Requirement | In prototype | How |
|---|---|---|---|
| 1 | Hybrid intelligence | Design | Retrieve 2–3 similar trios (by meaning, filtered by the user's brands) and inject their definitions and SQL patterns. Numbers always come from today's query, never from old reports. Curation: analysts add trios; good agent answers are promoted after human review; trios that use outdated definitions are retired. |
| 2 | Safety & PII | **Yes** | Identity from a trusted source; SQL policy; sanitizer before the LLM; input guard for off-topic and injection; output check for PII patterns. |
| 3 | Destructive ops | **Yes** | Owner-scoped report store, ADK tool confirmation showing the exact list, hard delete by id. |
| 4 | Learning loop | Design | User level: preferences (format, depth, charts) extracted after sessions and injected into instructions. System level: failure clustering from traces feeds prompt fixes and new golden trios. |
| 5 | Resilience | **Yes** | Model retry + `FallbackModel`; bounded reflect-and-retry for SQL errors and empty results; LLM call cap; errors become messages, never crashes. |
| 6 | Quality assurance | Design | Golden trios double as an eval set: trajectory and tool-use checks plus LLM-as-judge rubrics before each deploy (`adk eval`), with fixed date ranges because the data changes daily. |
| 7 | Observability | **Yes** | Span per model/tool call; metrics: success rate, retries, guard rejections, fallback usage, LLM calls and latency per question; trace lookup by session for deep dives. |
| 8 | Persona management | Design (cheap to demo) | Tone instructions are loaded at run time from a versioned store, so non-developers edit them without a redeploy. The safety section of the prompt is fixed and not editable. |
| — | Extensibility | Design | New capabilities are new tools (or MCP toolsets): charts, email, web search. Outward-facing tools such as email go behind the same confirmation gate as delete. |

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

## 9. Open items for v2

- Measure LLM calls, latency and token use per question type on the walking skeleton, then set the call budget and
  cap. **(to measure)**
- Decide whether the input guard needs its own model call or can be rule-based. **(to measure)**
- Confirm the trace content policy for the local store (masked content vs no content).
