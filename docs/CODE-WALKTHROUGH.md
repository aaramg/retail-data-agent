# Code Walkthrough Guide

A guided tour through the codebase, file by file. Follow this document top to bottom — it mirrors the order you'd
explain the code in a live walkthrough: how the program starts, how it is wired, the rules it enforces, the adapters
it talks through, the agent that orchestrates, and finally one question from start to finish.

---

## 1. Entry Point

### `pyproject.toml` — `[project.scripts]`

`retail-agent = "retail_agent.cli.main:main"`. `pip install -r requirements.txt` installs the package (the `-e .`
line) and creates the `retail-agent` command.

### `src/retail_agent/cli/main.py` — The Program

Start here. `main()`:

1. Parses the subcommand: `chat --user <id>`, `stats [--last N]`, `trace [invocation_id] [--content]`
2. Loads `.env`, builds `Settings` — a missing key stops startup with "Configuration is incomplete; see .env.example"
3. Configures logging to `.data/agent.log` (a file, so logs never mix with the chat)
4. Builds the Dishka container (`build_container`), which also switches on local tracing
5. Runs the command; `finally` closes the container (and with it the BigQuery client)

Key functions:
- `run_chat()` — opens a chat for the user; an unknown user gets the list of known ones, any other startup failure is
  logged with its stack trace and shown as one line
- `converse()` / `answer()` — the prompt loop; `exit`, `quit`, Ctrl-D or Ctrl-C leave; a failing turn is logged and
  the chat continues
- `settle_confirmations()` — human-in-the-loop: shows each pending confirmation and resumes the run with all answers
- `read_approval()` — only `yes` / `y` approves; any other answer, Ctrl-C or Ctrl-D cancels
- `show_stats()`, `show_trace()` — the observability commands

This is the outermost boundary, so it is where unexpected errors are caught and logged.

---

## 2. Configuration

### `src/retail_agent/config.py` — All Settings

Every configuration value lives here. **`Settings(BaseSettings)`**, frozen, reads `.env` and the environment with the
`AGENT_` prefix:

- `google_api_key` (`SecretStr`), `google_cloud_project` — the only required values (standard Google names, no prefix)
- `primary_model`, `fallback_model`, `model_http_attempts`, `thinking_level` — Gemini (D2, D6)
- `max_llm_calls_per_turn`, `max_tool_retries` — step and retry budgets (D8)
- `max_scan_bytes`, `max_result_rows`, `query_timeout_seconds` — BigQuery limits (D3)
- `users_file`, `data_dir` — profiles file and local data
- `trace_content`, `show_thoughts` — development switches for deep debugging (off by default)

No class receives the whole `Settings`: `wiring.py` passes each one only the values it needs.

### `.env.example`

Documents every setting, grouped and commented. `tests/test_env_example.py` fails if a setting is missing from it or if
it ever contains a value for the key.

---

## 3. Dependency Injection

### `src/retail_agent/wiring.py` — The Composition Root

The Dishka container — Uncle Bob's "Main". Think of it as Spring's `@Configuration` class. It is the only module that
knows every concrete class and the only one that imports `dishka`; an architecture test enforces that.

**APP scope (created once):**

```
Settings
  → bigquery.Client → BigQueryWarehouse (Warehouse port)
  → DataCatalog (THELOOK_CATALOG) → SqlPolicy, ResultSanitizer, AnalystInstruction
  → QueryService → AnalysisTools (run_query)
  → SqliteReportStore (ReportStore port) → ReportLibrary → ReportTools (save / list / delete)
  → FallbackModel [Gemini primary, Gemini fallback]
  → App (LlmAgent + plugins) + SqliteSessionService → Runner
  → TomlUserDirectory (UserDirectory port), SqliteMetricsStore (MetricsStore port)
  → AnalystChat
  → SqliteTraceReader (TraceReader port) → TurnInspector
```

Key points:
- Providers return the **port** type (`-> Warehouse`), so consumers never see the vendor class
- `bigquery_client` is a generator: `yield` provides the client, `close()` runs when the container closes
- `build_container()` calls `enable_local_tracing()` first, because OpenTelemetry providers are global
- `turn_config()` builds the `RunConfig` once: hard step limit and whether content goes into spans

---

## 4. Domain — The Rules

Pure Python: no Google SDK, no DI, no UI (architecture test). Everything here is unit tested in milliseconds.

### `domain/user_scope.py` — Who May See What

`UserScope(user_id, all_brands, brands)`. A validator allows exactly two shapes: every brand, or a non-empty brand
list. Frozen. The most important object for safety: it comes from a trusted source, never from the conversation.

### `domain/user_directory.py` — Identity Port

`UserDirectory.get(user_id) -> UserProfile`, `UnknownUserError` (lists the known users). Prototype adapter reads a
TOML file; production reads JWT claims.

### `domain/table_spec.py` and `domain/thelook_tables.py` — The Semantic Layer

The four tables as Pydantic models:
- class docstring → table description, `Field(description=...)` → column description
- `Literal[...]` → allowed values ("one of Cancelled | Complete | ...")
- `Annotated[str, PII]` → personal data: hidden from the prompt and refused by the policy
- `SqlType("GEOGRAPHY")` for types Python cannot express

`table_spec(model)` turns a model into a `TableSpec`. One source of truth for the prompt, the PII list and the drift
tests.

### `domain/catalog.py` and `domain/thelook.py` — The Data Catalog

`DataCatalog(project, dataset, table_specs, scoped_views, notes)`. A validator requires exactly one scoped view per
table. `THELOOK_CATALOG` defines:
- **Scoped views** — the brand filter per table: products by brand; order items through products; orders and users
  through the user's brand items. Orders also replace `num_of_item` with the user's own item count, so a mixed-brand
  order reveals nothing about other brands.
- **Notes** — two class-level dialect rules for the model (TIMESTAMP vs DATE functions; apostrophes in literals)

### `domain/sql_policy.py` — The SQL Policy

`SqlPolicy.approve(sql, scope) -> ApprovedQuery`, or `QueryRejectedError(reason, message)`. Works on the sqlglot
syntax tree (BigQuery dialect), not on text:

1. Exactly one statement, read-only (no DML, DDL, scripting)
2. No CTE named like a catalog table
3. Only the four tables
4. No personal-data name anywhere — column, `WHERE`, `JOIN ... USING`, alias (fail-closed)
5. No `*` over `users` (except `COUNT(*)`), no whole-row selection (`SELECT u`, `TO_JSON_STRING(u)`)
6. Every table replaced: fully qualified for the CEO, the scoped view subquery (same alias) for a manager; brand
   literals are built through the tree, so a brand name cannot inject SQL

Each rejection message is written for the model, so it can correct the query.

### `domain/query_rejection.py`

`RejectionReason` (`syntax_error`, `multiple_statements`, `not_read_only`, `table_not_allowed`, `pii_column`,
`row_expansion`, `scan_too_large`) and `QueryRejectedError`.

### `domain/warehouse.py` and `domain/query_result.py` — Warehouse Port

`Warehouse.estimate_scan_bytes(ApprovedQuery)` and `Warehouse.run(ApprovedQuery, max_rows)`. Accepting only
`ApprovedQuery` means the type system will not let unapproved SQL reach the warehouse. Errors: `InvalidQueryError`
(the model can fix it) vs `WarehouseUnavailableError` (it cannot). `QueryResult(columns, rows, truncated)` holds
plain values, no pandas.

### `domain/query_service.py` — The Use Case

`QueryService.execute(sql, scope)`, in this order:

1. Policy approves and scopes the SQL
2. Dry run: refuse above `max_scan_bytes` with advice to filter (D3)
3. Run, at most `max_rows` rows
4. Sanitize before anyone, the model included, sees the result

### `domain/result_sanitizer.py` — Last Line of Defense

Redacts personal-data columns and email patterns, and **counts** redactions. The policy should make it a no-op, so
any non-zero count is a policy-gap alert. `scrub_emails()` is reused for saved reports.

### `domain/report_library.py` — Saved Reports

`Report(report_id, owner_id, conversation_id, title, question, sql, content, created_at)`, `ReportStore` port, and
`ReportLibrary`:
- `draft()` builds a report (new id, time, emails scrubbed); `save()` stores it
- `list()`, `find(owner, mentioning, conversation_id)` — always filtered by owner
- `delete(owner, report_ids)` — the store also checks the owner in SQL

### `domain/turn_metrics.py` — Agent Metrics

`TurnRecord` (one per turn: stop reason, steps, queries, rejected / invalid SQL, redactions, tokens, cached tokens,
latency, models, fallback used), `MetricsStore` port, `summarize()` and a nearest-rank `percentile()`.

### `domain/trace.py` and `domain/table_schema.py` — Read Ports

`TraceReader.spans_for(session_id, invocation_id)` → `TraceSpan` (timing, error, optional captured content).
`SchemaReader` → `TableSchema`, used by the drift tests.

---

## 5. Infrastructure Adapters

### `infra/bigquery_warehouse.py` — BigQuery Adapter

Anti-corruption layer: BigQuery types and exceptions stop here.
- Job config: `dry_run`, `maximum_bytes_billed` (second cost guard), timeout, `app` label, query cache off for dry runs
- Reads `max_rows + 1` rows to detect truncation; converts rows to plain values (`to_cell_value`)
- `translate_bigquery_errors()`: HTTP 400/404 → `InvalidQueryError` with BigQuery's message (request URL removed);
  other API errors, timeouts, network errors → `WarehouseUnavailableError`
- Logs job id, rows and bytes billed

### `infra/bigquery_schema_reader.py`

Reads the live table schemas from metadata (free, scans no data) for the drift tests.

### `infra/toml_user_directory.py` — Profiles File

Reads `config/users.toml` (`extra="forbid"`, so a typo fails at startup). Prototype stand-in for JWT claims.

### `infra/sqlite_report_store.py` and `infra/sqlite_metrics_store.py`

One SQLite connection per operation (safe from worker threads), bound parameters only. Delete is
`DELETE ... WHERE owner_id = ? AND report_id IN (...)`. Production: SQLAlchemy + Alembic on Cloud SQL (HLD §8).

### `infra/tracing.py` — Where Spans Go

`enable_local_tracing()` registers ADK's `SqliteSpanExporter` (`.data/traces.db`); the standard `OTEL_EXPORTER_OTLP_*`
variables can add Cloud Trace or Langfuse without code. `SqliteTraceReader` selects one invocation's spans and turns the
OpenTelemetry GenAI content attributes (system instructions, input / output messages, tool arguments and results) into
readable text.

---

## 6. Agent Core — The Orchestration

Thin ADK layer: it translates between the framework and the domain; decisions stay in the domain.

### `agent/analyst.py` — Agent Assembly

`build_analyst_app()`:
1. `LlmAgent("analyst")` with the model, the instruction and four `FunctionTool`s (`run_query`, `save_report`,
   `list_reports`, `delete_reports`)
2. `generate_content_config`: thinking level as a parameter (D6), optional reasoning summaries
3. `App` with two plugins: `ToolResultRetryPlugin` and `SoftBudgetPlugin`

One tool-using agent, no fixed workflow graph: safety lives in the code every query passes through (HLD §3).

### `agent/instruction.py` — System Prompt

`AnalystInstruction` is an ADK instruction provider (a callable, so `{...}` in the text is never treated as a state
placeholder):

```
static (built once, cacheable): role → hard rules with reasons → querying → saved reports → answer format
                                → tables (rendered from the table models, PII columns left out) → notes
dynamic (per request, last):    today's date, who the user is, which brands they can see → closing reminder
```

Static first, volatile last, so Gemini's implicit cache can reuse the prefix (D5).

### `agent/session_state.py` — What the Session Remembers

- `user_scope`, `user_display_name` — written once when the session is created, never by the model or tools
- `recent_analysis` — the question and the SQL the latest turn actually ran, keyed by tool call id (parallel calls are
  deep-merged by ADK; lists would be replaced), so saved reports carry real provenance

### `agent/analysis_tools.py` — `run_query`

Reads the scope from session state (never from the model), runs `QueryService` in a worker thread, records successful
SQL. Translates outcomes into results the model can read:

| Status | Meaning |
|---|---|
| `ok` | rows, `row_count`, `truncated`; a `note` when empty; `redacted_cells` when the sanitizer acted |
| `rejected` | the policy refused it — message says what to fix |
| `invalid` | BigQuery refused it — BigQuery's message |
| `unavailable` | outage or timeout — tell the user and stop |

Correctable failures are data, not exceptions: the model can only fix what it can read.

### `agent/tool_retry_plugin.py` — Bounded Self-Correction

Extends ADK's `ReflectAndRetryToolPlugin` so `rejected` and `invalid` results count as failures. Up to 2 consecutive
corrections per turn; the third failure tells the model to stop and explain.

### `agent/soft_budget_plugin.py` — Graceful Step Budget

ADK's `max_llm_calls` is a hard stop that discards the turn's work. On the last allowed call this plugin sets function
calling to `NONE` (tool declarations unchanged, so the cache holds) and adds "this is your last step". The model answers
with what it has; the hard limit stays as the backstop (D8).

### `agent/report_tools.py` — Saved Reports and Human-in-the-Loop

- `save_report(title, content)` — only on explicit request; question and SQL attached by code from `recent_analysis`
- `list_reports()` — titles and dates of the user's own reports
- `delete_reports(mentioning, conversation)`:
  1. First call: find the user's matching reports → `tool_context.request_confirmation(hint, payload={report_ids})`
     → the run pauses
  2. The CLI shows the exact list and asks for `yes`
  3. ADK re-runs the same call with the decision: declined → `declined_by_user` ("their decision, not an error: do
     not retry"); approved → delete exactly the ids that were shown

### `agent/turn.py` — One Turn

`run_turn(runner, user_id, session_id, message, run_config)` consumes ADK's event stream into a `_TurnTally`: steps,
tokens, models, queries and their statuses (including results the retry plugin rewrote), redactions, pending
confirmations, the answer (reasoning summaries excluded). It always returns a `TurnResult` with a `StopReason`:
`answered`, `awaiting_confirmation`, `call_budget_exhausted`, `model_unavailable`, `failed`.

### `agent/chat.py` — Conversations

- `AnalystChat.open(user_id)` — looks up the profile, creates the session with the scope already in its state
- `ChatSession.ask(text)` / `decide(decisions)` — runs a turn and records a `TurnRecord` for every turn, paused and
  resumed ones included

### `agent/inspection.py` — Deep Dive

`TurnInspector.inspect(invocation_id)` joins the turn's messages from the session store (thoughts, text, tool calls
with SQL, results, confirmations) with its spans from the trace store.

---

## 7. CLI Presentation

### `src/retail_agent/cli/rendering.py`

- `render_turn()` — the answer as Markdown plus a cost line: LLM calls · queries · input tokens (cached) · seconds ·
  model
- `render_confirmation_request()` — the yellow panel with the exact list
- `render_stats()` — summary table and recent turns with invocation ids
- `render_inspection()` — messages, span tree with timings, and with `--content` the captured prompt, model output,
  SQL and results (system prompt and first input shown once)

Text from the user, the model or an error is escaped: square brackets are content, not Rich markup.

---

## 8. Development UI

### `dev/adk_web/retail_data_agent/agent.py` — `adk web` Entry Point

Development only. Builds the same `App` from `AppProvider` and adds `DevProfilePlugin`, which gives each new `adk web`
session the profile named by `ADK_WEB_USER` (default `ceo`). Run on the CLI's session store so CLI conversations are
visible event by event:

```bash
adk web --session_service_uri sqlite:///.data/sessions.db dev/adk_web
# http://localhost:8000/dev-ui/?app=retail_data_agent&userId=ceo
```

### `config/users.toml`

Three demo profiles: `ceo` (every brand), `levis-manager` (Levi's), `outdoor-manager` (Columbia, Carhartt, The North
Face).

---

## 9. Tests

### Test Structure

```
tests/
  domain/          -- rules, no network                                          70
    test_sql_policy.py          -- statements, tables, PII (incl. USING), CTE shadowing, *, scoping, injection
    test_query_service.py       -- order of policy → dry run → run → sanitize, scan budget
    test_result_sanitizer.py    -- column and email redaction, redaction count
    test_report_library.py      -- ownership, search, email scrubbing
    test_catalog_and_scope.py, test_table_spec.py, test_turn_metrics.py
  agent/           -- real ADK runner, fake LLMs, no Gemini                      35
    test_delete_reports_confirmation.py -- pause with exact list, yes, no, two requests, metrics
    test_turn_failure.py, test_turn_answer.py -- failed turns recorded, reasoning never in the answer
    test_analysis_tools.py, test_instruction.py, test_soft_budget_plugin.py,
    test_session_state.py, test_inspection.py
  infra/           -- adapters against fakes                                    31
    test_bigquery_warehouse.py, test_sqlite_report_store.py, test_sqlite_metrics_store.py, test_tracing.py
  cli/             -- rendering escapes markup, Ctrl-C at a confirmation cancels  9
  architecture/    -- the Dependency Rule, read statically with ast             4
  test_env_example.py -- every setting documented, no secrets                   2
  integration/     -- real BigQuery, skipped without credentials               22
    test_sql_policy_on_bigquery.py      -- rewritten SQL passes dry runs; scoped order item counts
    test_bigquery_warehouse_on_bigquery.py
    test_table_models_match_bigquery.py -- schema drift: columns, types, allowed values
```

### Test Philosophy

- **No network for unit tests** — no Gemini key, no GCP credentials, no BigQuery
- **Mock at the boundary** — fake the port (`ReportStore`, `MetricsStore`, `Warehouse`, the LLM via `BaseLlm`), not
  internal functions
- **Each layer tests its own logic** — the domain without ADK, the agent with a scripted model on the real runner
- **Architecture as a test** — a forbidden import (domain → `google`, agent → `google.cloud`, anything but `wiring.py`
  → `dishka`) fails the build
- **Naming: `test_<unit>_<scenario>_<expected>()`**
- Every fix starts with a test that fails on the old code

### Run Commands

```bash
pytest -m "not integration"      # 151 tests, ~2 s, no credentials
pytest                           # all 173, needs GOOGLE_CLOUD_PROJECT and gcloud ADC
ruff check . && ruff format --check .
mypy
```

---

## 10. Request Flow Summary

A single question flows through:

```
1. CLI prompt (cli/main.py: answer)
   ↓
2. ChatSession.ask → run_turn (agent/chat.py, agent/turn.py)
   → RunConfig: step limit 8, content capture off unless AGENT_TRACE_CONTENT
   ↓
3. ADK Runner loads the session (scope already in state)
   → AnalystInstruction renders: static prefix + date, user, brands
   ↓
4. Step loop (one LLM call per step; SoftBudgetPlugin counts, last step has tools off)
   → FallbackModel: primary Gemini, 2 HTTP attempts, then the fallback model
   → the model answers in text, or calls run_query (several in one step run in parallel)
   ↓
5. run_query (agent/analysis_tools.py)
   → scope from session state
   → QueryService: SqlPolicy (checks + brand scoping) → dry run → BigQuery → ResultSanitizer
   → result as data: ok / rejected / invalid / unavailable
   → ToolResultRetryPlugin: rejected or invalid → reflect and retry, at most 2 in a row
   ↓
6. Final answer → TurnResult (stop reason, steps, queries, tokens, models, seconds)
   → TurnRecord written to the metrics store; spans in .data/traces.db; events in the session store
   ↓
7. CLI renders the answer and the cost line
```

A delete adds a pause in step 5: `delete_reports` requests confirmation → the turn ends with
`awaiting_confirmation` → the CLI shows the exact list → `decide()` resumes the same call → only the shown reports of
that owner are deleted.
