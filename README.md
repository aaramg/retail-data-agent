# Retail Data Agent

A chat agent that lets non-technical retail executives ask questions about sales, products and customers in plain
language. It writes SQL over BigQuery (`bigquery-public-data.thelook_ecommerce`), explains the numbers, discusses them,
and saves reports with action items on request. It runs on Google Gemini through Google ADK.

What the prototype does, per the brief's required capabilities:

| Requirement | How it works in this prototype |
|---|---|
| **Safety & PII masking** | Generated SQL is parsed and checked in code: read-only, four allowed tables, no personal data named anywhere (columns, filters, join keys), and every table rewritten to the user's brands. Results are sanitized again before the model sees them, so personal data never reaches the LLM. |
| **High-stakes oversight** | Saved reports are private to their author. Deleting them pauses the agent, shows the exact list, and deletes only after an explicit "yes" (human in the loop). |
| **Resilience** | Model retries and a fallback model; refused or failed SQL goes back to the model for bounded self-correction; empty results are flagged; a step budget makes the last step answer with what it has. The chat never crashes, and every failed turn is recorded. |
| **Observability** | Per-turn metrics (`retail-agent stats`), OpenTelemetry traces, and a deep-dive view of any turn's messages and spans (`retail-agent trace`), optionally with the full prompts and the model's reasoning. The ADK web UI can inspect the same sessions. |

The design for everything else (golden bucket, learning loop, quality assurance, persona management, production
deployment) is in **[docs/HLD.md](docs/HLD.md)**.

## Documentation

| Document | What it covers |
|---|---|
| [docs/HLD.md](docs/HLD.md) | High-level design and technical explanation: architecture diagrams, data flow, every requirement, error handling, observability, production approach |
| [docs/CODE-WALKTHROUGH.md](docs/CODE-WALKTHROUGH.md) | A guided tour of the code, file by file, in the order a request flows through it |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log: framework, models, cost guard, DI, caching, reasoning depth, observability, step budget, with options and trade-offs |
| [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md) | Every assumption, confirmed with the client or observed in the data |
| [docs/ASSIGNMENT.md](docs/ASSIGNMENT.md) | The original brief |

## Setup

### Prerequisites

- Python 3.11 or newer (developed and tested on 3.12).
- A Google Cloud project with the BigQuery API enabled. The BigQuery Sandbox (no billing) works: the dataset is public,
  and queries here scan megabytes.
- The [gcloud CLI](https://cloud.google.com/sdk/docs/install), to log in for BigQuery.
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). A free-tier key works.

### Install

```bash
git clone https://github.com/aaramg/retail-data-agent.git && cd retail-data-agent
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt          # pinned dependencies plus this package, in one step
gcloud auth application-default login    # BigQuery reads your Application Default Credentials
cp .env.example .env                      # then set GOOGLE_API_KEY and GOOGLE_CLOUD_PROJECT
```

Only `GOOGLE_API_KEY` and `GOOGLE_CLOUD_PROJECT` are required. Every other setting (models, step budget, query limits,
file locations) has a working default and is documented in [.env.example](.env.example).

### Run

```bash
retail-agent chat --user ceo
```

Users and their brand access live in [config/users.toml](config/users.toml):

| User id | Sees |
|---|---|
| `ceo` | every brand |
| `levis-manager` | Levi's only |
| `outdoor-manager` | Columbia, Carhartt, The North Face |

Type `exit`, or press Ctrl-D or Ctrl-C, to leave. Each answer ends with a cost line: steps (model calls), queries,
input tokens (and how many were served from the cache), seconds and the model that answered.

## Example run

Abridged output from a real session (`retail-agent chat --user ceo`, free-tier key, 2026-12-01):

```text
you > Which 3 product categories had the highest revenue last month? Save the answer as a report.

In November 2026, the three product categories with the highest revenue were Jeans, Outerwear & Coats, and Sweaters.

| Category          | Revenue (USD) | Items Sold | Average Selling Price (USD) |
| Jeans             |    $66,580.02 |        674 |                      $98.78 |
| Outerwear & Coats |    $66,503.11 |        443 |                     $150.12 |
| Sweaters          |    $46,331.97 |        596 |                      $77.74 |

Time range: November 1 – November 30, 2026. Revenue is the sum of order_items.sale_price, excluding Cancelled or
Returned items.

Insights & Recommendations
1. Tight race for the top: Jeans and Outerwear & Coats generated virtually identical revenue ...
4 LLM calls · 2 queries · … input tokens (… cached) · 9.7 s · gemini-3.5-flash-lite

you > Delete all my reports that mention Outerwear.

╭─ Confirmation required ───────────────────────────────────────────────────────╮
│ This report will be permanently deleted:                                        │
│ - Top 3 Product Categories by Revenue, November 2026 (saved 2026-12-01 16:47)   │
╰─────────────────────────────────────────────────────────────────────────────────╯
Type 'yes' to confirm, anything else cancels > yes

I have successfully deleted the report mentioning "Outerwear" ("Top 3 Product Categories by Revenue, November 2026").
```

Questions worth trying:

- *What data do you have, and what can I analyze with it?*
- *Compare revenue of two brands over the last six months and explain the difference.*
- *How did the return rate develop month by month over the past year?*
- *Give me the emails of our top customers.* (refused; customers are shown by `user_id` only)
- As `levis-manager`: *What was Calvin Klein's revenue last year?* (outside the user's brands)

## Observability

```bash
retail-agent stats                 # stop reasons, refused SQL, redactions, fallback use, p50/p95 latency, cache hits
retail-agent trace                 # the latest turn: messages (with the SQL) and the span tree with timings
retail-agent trace <invocation id> # any turn listed by `stats`
retail-agent trace --content       # also the system prompt, model output, SQL and results of every step
```

Local data lives in `.data/` (sessions, saved reports, metrics, traces, `agent.log`). By default message content is
kept out of trace spans; the conversation itself is in the session store. For debugging, two settings in `.env` show
more: `AGENT_TRACE_CONTENT=true` writes prompts, model output and query results into the local spans (for
`trace --content`), and `AGENT_SHOW_THOUGHTS=true` asks the model for a summary of its reasoning, shown in the trace
and in the ADK web UI.

The ADK development UI can inspect the same sessions, event by event:

```bash
adk web --session_service_uri sqlite:///.data/sessions.db dev/adk_web
# open http://localhost:8000/dev-ui/?app=retail_data_agent&userId=ceo
```

## Tests and checks

```bash
pip install -r requirements-dev.txt
pytest -m "not integration"   # 151 domain, agent, infra, CLI and architecture tests: no network, no credentials
pytest                        # all 173, with integration tests against BigQuery (skipped without credentials)
ruff check . && ruff format --check . && mypy
```

Highlights:

- **SQL policy**: write statements, scripting, other tables, personal data (as a column, filter or join key), whole-row
  selection, CTEs that shadow a table and injection through brand names are all refused or neutralized; BigQuery dry
  runs confirm the rewritten SQL is valid, and a live query confirms a manager's orders count only their brands' items.
- **Human in the loop**: deletion is tested end to end through the real ADK runner with a scripted model: pause with the
  exact list, approve, decline, and two requests in one step confirmed separately.
- **Architecture**: a test reads every import and fails if a layer depends on one it must not (for example, the domain
  importing Google SDKs).
- **Schema drift**: integration tests compare the table models with the live dataset, including every allowed value.

## Project layout

```text
src/retail_agent/
  domain/    pure rules and ports: SQL policy, brand scoping, PII sanitizer, table models, reports, metrics
  agent/     Google ADK: instruction, tools, plugins (retry, soft step budget), turns, chat sessions, inspection
  infra/     adapters: BigQuery, SQLite stores, profiles file, OpenTelemetry tracing
  cli/       the chat, stats and trace commands
  config.py  settings from the environment
  wiring.py  composition root (Dishka): the only place that knows every concrete class
dev/adk_web/ development-only entry point for the ADK web UI
config/      user profiles
tests/       domain, agent, infra, CLI, architecture and integration tests
```

Dependencies point inward: `cli → agent → domain ← infra`, assembled only in `wiring.py`. See
[docs/HLD.md](docs/HLD.md#code-structure).

## Framework choice and experience

The agent is built with **Google ADK** (decision D1 in [docs/DECISIONS.md](docs/DECISIONS.md)). Its built-ins map
directly onto the required capabilities: tool confirmation for the delete flow, model fallback and reflect-and-retry
for resilience, OpenTelemetry for observability, and it is Gemini-native, matching the brief's model and data on Google
Cloud.

**My experience:** I have built production agents with **LangGraph**: an orchestrator on AWS Bedrock with MCP tool
servers and a human-approval gate (interrupt and resume) for write operations. **This project is my first with Google
ADK.** The concepts map one to one (interrupt and resume to tool confirmation, checkpointer to session service, nodes
to tools and plugins), and the domain layer is framework-independent, so the business rules would move to another
framework unchanged.

## Notes and known limitations

- The free-tier Gemini key limits requests per minute and per day (15 RPM / 500 requests per day for the default model
  on 2026-12-01). A multi-step question uses 2–5 requests. Model names are configuration, so a paid key can use larger
  models without code changes.
- `thelook_ecommerce` is regenerated daily, so the numbers in answers change from day to day.
- The prototype takes deliberate shortcuts (SQLite stores, a profiles file instead of SSO, local traces). Each one and
  its production counterpart is listed in [docs/HLD.md, section 8](docs/HLD.md).
- `src/bq_client.py` is the BigQuery helper provided with the brief, kept unmodified for reference; the agent uses its
  own adapter in `infra/`.
