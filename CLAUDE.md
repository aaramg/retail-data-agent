# Retail Data Agent — take-home assignment

Opsfleet "AI Engineer" technical assignment. The full brief is in `docs/ASSIGNMENT.md`; read it first.

## Context

- Channel: Slack `#t-ai-aram-arzumanyan` (Opsfleet workspace). Technical contact: Roi Hezkiyahu (AI Team Lead). Opsfleet plays the client — clarifying questions and visible reasoning are part of the evaluation.
- Israel-based team works Sunday–Thursday. Target submission: **Sunday, Dec 6, 2026** (hard limit one week from Nov 30).
- Assessment weight: system design and technical explanation first, then an elegant prototype.
- Expected effort: 6–12 hours.

## Scope

- **Design only (in docs):** Hybrid Intelligence (golden bucket), Learning Loop, Quality Assurance, Persona management, extensibility.
- **Must work in the prototype:** Safety & PII masking, destructive-op confirmation (saved reports), resilience / self-correction, observability, CLI chat.
- Dataset: `bigquery-public-data.thelook_ecommerce` (`orders`, `order_items`, `products`, `users`). LLM: Google Gemini (they test with a Gemini key).
- Deliverable: a public GitHub repo with docs, source and a Mermaid architecture diagram, runnable on another machine.

## How we work (communication is evaluated)

The recruiter's brief for this stage: *"pay particular attention to clear and structured communication when explaining
your approach and technical decisions… ask questions whenever something is unclear and share your thoughts throughout
the process. Our team values proactive communication and engagement."* Any AI tools are allowed. More time can be
requested if needed.

So the process is part of the deliverable:

- **Ask early, as a client conversation.** Ambiguities (user ↔ product scope, which fields are PII, report storage,
  persona editors, scale/SLAs) go to Roi in the Slack channel. Draft them in `.local/slack/` for Aram to send — never
  post anything directly. Batch questions; don't send one at a time.
- **Record assumptions.** Every assumption made without an answer goes into `docs/ASSUMPTIONS.md`, marked
  *assumed* or *confirmed by Roi (date)*. When an answer arrives, update the entry.
- **Record decisions.** Every significant technical choice (framework, model, storage, guard strategy, retry budget)
  goes into `docs/DECISIONS.md`: context → options considered → decision → why → trade-offs. The final write-up is
  built from this log.
- **Share progress at milestones.** After each milestone (plan, HLD draft, working guardrails, working prototype,
  docs complete), draft a short Slack update in `.local/slack/`: what's done, what's next, any open question.
- **Mind the calendar.** The team works Sunday–Thursday. Questions sent on Friday or Saturday wait until Sunday, so
  send blocking questions by Thursday.
- **No surprises at the end.** If the Dec 6 target is at risk, draft a heads-up message early rather than late.

## Hard rules

- **Public repo — no secrets, ever.** Keys live only in `.env` (gitignored); commit `.env.example` only.
- No Claude co-author line in commits.

## Commands

- Install: `pip install -r requirements-dev.txt` (Python 3.11+)
- Run tests: `pytest`
- Run linter: `ruff check . && ruff format --check .`
- Run type check: `mypy src/`

## Architecture Layers

```
src/retail_agent/
  domain/      -- pure types and rules: Report, UserScope, SQL policy, PII policy (no SDK imports)
  agent/       -- Google ADK agents/workflow, tools, plugins, prompts (thin orchestration layer)
  infra/       -- adapters: BigQuery, Gemini, report store, trace writer (vendor SDKs live only here)
  cli/         -- interactive chat loop (thin presentation layer)
  config.py    -- Pydantic settings (shared, not inside any layer)
  wiring.py    -- composition root: Dishka providers and container (the only module that imports dishka)
```

The `domain/` layer decides. The `agent/` layer orchestrates. The `infra/` layer adapts. The `cli/` layer presents.
The provided `bq_client.py` is an infra adapter and belongs in `infra/`.

## Coding Standards

- Python 3.11+, strict typing, Pydantic for data contracts
- Ruff for linting, mypy for type checking

### Clean Code (mandatory)

- **SRP** — every function/class does one thing
- **One abstraction level per function** — don't mix policy decisions with implementation details
- **DRY** — no duplicated knowledge; extract when the duplication represents the same concept
- **DIP** — depend on abstractions, not concretions; no tight coupling to infrastructure in domain logic
- **Small functions** — if a function needs a comment explaining a section, that section is a new function
- **No hacks** — no `type: ignore` without a reason in the same line, no bare `except Exception` without logging,
  no `None` flowing silently through typed boundaries
- **Naming** — names reveal intent; no abbreviations, no generic names (`data`, `info`, `manager`,
  `handler`); functions are verbs, classes are nouns
- **No side effects** — a function that says it does X should not also secretly do Y
- **OCP** — extend by adding new files (new tools, new adapters), not modifying existing working code
- **LSP** — every subclass must be fully substitutable through its base class
- **ISP** — keep interfaces narrow; don't force implementers to depend on methods they don't use
- **Error handling** — catch at system boundaries (CLI loop, infra adapters), not deep in domain logic.
  Log context before re-raising. Never swallow exceptions silently.
- **Fail fast** — validate inputs at the boundary and raise clear errors immediately. Don't let
  `None` or invalid data drift through multiple layers before failing with an obscure traceback.
- **Law of Demeter** — a function only talks to its direct collaborators, not their internals.
- **Command-Query Separation** — a function either performs an action (command) or returns data
  (query), never both. Side-effecting functions return `None`; data-returning functions are pure.
- **Immutability** — prefer frozen Pydantic models (`model_config = ConfigDict(frozen=True)`) and
  immutable data structures. Mutable shared state is a bug waiting to happen.

### Clean Architecture (mandatory)

- **Dependency Rule** — dependencies point inward. Outer layers (CLI, infra adapters) depend on inner
  layers (domain, contracts), never the reverse.
- **Boundaries** — infrastructure details (BigQuery, Gemini, SQLite) stay behind interfaces.
  Domain logic never imports `google.cloud`, `google.genai`, `google.adk` or any provider SDK.
- **Use Cases over Frameworks** — business rules (SQL policy, PII masking, report ownership) are testable
  without Gemini or BigQuery.
- **Stable Abstractions** — things that change often (LLM models, prompts, data stores) depend on
  things that change rarely (contracts, interfaces, domain models).
- **Humble Objects** — keep framework-coupled code (ADK agents, tools, plugins, CLI loop) thin; push logic into
  plain-Python classes that know nothing about the framework.
- **Testability** — if a class can't be unit-tested without Gemini or BigQuery, the boundary is in the wrong place.
- **Ports and Adapters** — define abstract base classes (ports) in the inner layer that needs them.
  Outer layers provide concrete implementations (adapters). Use ABCs (`abc.ABC` + `@abstractmethod`),
  not `typing.Protocol` — ABCs are explicit, IDE-navigable, and make the hierarchy visible.
- **Anti-Corruption Layer** — translate vendor types at the boundary. ADK events, `google.genai` types, BigQuery rows and
  DataFrames, Gemini responses do not leak into domain logic.
- **Composition root (Uncle Bob's "Main")** — Dishka wires everything in `wiring.py` and nowhere else. Domain,
  agent and infra classes take dependencies through their constructors and never import `dishka` (no `@inject`,
  no `FromDishka` outside `wiring.py`/`cli/` entry point). Lifetimes: `Scope.APP` for clients, stores and config;
  `Scope.REQUEST` for per-question context. Tests build objects directly or override providers with fakes.
- **Config ownership** — configuration lives in `config.py`, not inside a layer. Prefer passing primitives
  or narrow config objects over the whole `Settings` class.
- **SRP at module level** — each module has one reason to change. If a module mixes concerns, split it.

### Testing Standards

- **Unit tests require no network** — no Gemini key, no GCP credentials, no BigQuery. If a test needs them,
  it's an integration test and lives in `tests/integration/`, skipped when credentials are absent.
- **Mock at the boundary, not in the middle** — fake the port (LLM, warehouse, report store), not internal functions.
- **Test naming** — `test_<unit>_<scenario>_<expected>()`, e.g. `test_sql_guard_ddl_statement_rejected()`.
- **Architecture tests** — `tests/architecture/` enforces the Dependency Rule by reading imports statically. A new
  forbidden import fails the build; extend `FORBIDDEN_IMPORTS` when a new layer or vendor SDK appears.
- **Each layer tests its own logic** — `tests/domain/` for rules, `tests/agent/` with a fake LLM,
  `tests/infra/` against fakes.

### Logging Conventions

- **Structured logging** — `logging.getLogger(__name__)` per module. Pass context as format args
  (`logger.info("Query returned %d rows", count)`), not f-strings.
- **Log levels** — `ERROR` needs attention, `WARNING` degraded-but-working (retry, fallback model),
  `INFO` lifecycle events, `DEBUG` request-level detail.
- **Boundaries log, domain doesn't** — the CLI and infra adapters own logging. Domain logic stays pure.
- **Logs are not traces** — the per-conversation trace (LLM calls, SQL, retries, tokens, latency) is written by the
  trace adapter, not by scattered log calls.
