# Decisions

Every significant technical choice is recorded here as context → options considered → decision → why → trade-offs.
The final write-up is built from this log. Entries are never deleted; a reversed decision is marked *superseded* and
points to the entry that replaced it.

---

## D1. Agent framework: Google ADK

*Date: 2026-12-01. Status: accepted.*

**Context.** The prototype must deliver four capabilities for real: safety and PII masking, a confirmation flow for
destructive operations, resilience with bounded self-correction, and observability. The LLM is Gemini, the data
lives in BigQuery, and the production story targets GCP. The brief also asks for the framework choice and an honest
statement of experience with it.

**Options considered.**

| Option | For | Against |
|---|---|---|
| LangGraph | I have used it in production. Explicit graph, `interrupt()` + checkpointer for human-in-the-loop. | Model fallback, tool self-correction, tracing and evaluation have to be built or brought in from extra vendors (LangSmith, Langfuse). Gemini goes through a LangChain wrapper. |
| Google ADK | Gemini-native. Built-in equivalents for most prototype requirements (see below). GCP deployment path (Cloud Run, Vertex AI Agent Engine). It's on Opsfleet's stack. | I have no prior experience with it. It moves fast: releases every 1–2 weeks, with breaking changes in minor versions. More opinionated runtime (Runner, Session, App). |
| Mastra | Modern, batteries included. | TypeScript. The rest of the stack and the team's expectations are Python. |

**Decision.** Google ADK, pinned to an exact version (`google-adk==2.15.1`).

**Why.** ADK's built-ins map directly onto the requirements, so prototype time goes into the domain rules and the
design instead of plumbing:

| Requirement | ADK building block |
|---|---|
| Destructive-op confirmation | `FunctionTool(require_confirmation=True)` / `request_confirmation()`. ADK verifies that the call it executes is the call the user approved, and gates each call separately. |
| Resilience | Per-model HTTP `retry_options`, `FallbackModel` on 429/5xx, `RetryConfig` on workflow nodes. Each layer owns one concern, so one error is not retried twice. |
| Self-correction | `ReflectAndRetryToolPlugin`: tool errors (including "soft" errors such as empty results) are fed back to the model as reflection, within a bounded retry budget. |
| Observability | OpenTelemetry spans for every model and tool call, a local SQLite span exporter, the BigQuery Agent Analytics plugin, and the `adk web` debug UI. |
| Guardrails | Plugin hooks (`before_model`, `before_tool`, `after_tool`) keep guards in one place, outside agent code. |
| Persona (design) | `InstructionProvider`: instructions are resolved at call time, so tone can change without a redeploy. |
| QA (design) | `adk eval`: trajectory, tool-use and rubric evaluators, pass@k / pass^k. |

**Trade-offs and mitigations.**
- *No prior ADK experience.* The concepts map one-to-one from LangGraph (interrupt ↔ tool confirmation, checkpointer
  ↔ SessionService, node ↔ workflow node, callback ↔ plugin). Stated honestly in the write-up.
- *Fast-moving API.* Exact version pin; upgrades are deliberate.
- *Framework lock-in.* The `domain/` layer (SQL policy, PII policy, report ownership) does not import ADK, so the
  business rules stay portable and testable without it.
- *Telemetry captures prompt and response content by default.* That is a PII path into the trace store, so content
  capture is configured explicitly (see the observability decision, to come).
- *ADK's BigQuery toolset blocks writes but knows nothing about PII or user scope.* Our own SQL guard is still required.

---

## D2. Models: `gemini-3.5-flash-lite` primary, `gemini-3.1-flash-lite` fallback

*Date: 2026-12-01. Status: accepted, revised the same day.*

**Context.** Reviewers run the prototype with a **free-tier** Google AI Studio key and asked for roughly 2–5 LLM
calls per query (A7). They warned that `gemini-4-hydrogen` will hit free-tier rate limits. A first version of this
decision picked hydrogen as primary, based on latency and reasoning strength alone. It was revised once the
free-tier constraint was confirmed.

**Options considered.** Free-tier limits as shown on our project's AI Studio Rate Limit page on 2026-12-01, plus
probe results from the same day:

| Model | RPM | RPD | Observed on free tier |
|---|---|---|---|
| `gemini-3.5-flash-lite` | 15 | 500 | Reliable, ~0.4–1 s on a trivial prompt, no thinking tokens |
| `gemini-3.1-flash-lite` | 15 | 500 | Separate quota from 3.5-flash-lite |
| `gemini-4-hydrogen` | 5 | 20 | Works; reasoning model, thinking tokens billed |
| `gemini-3.8-flash` | 5 | 20 | 503 "high demand" on repeated attempts |
| `gemini-3.7-flash` | n/a | n/a | Not listed for the free tier; 503 when called |
| `gemma-4-31b` | 30 | 14.4K | Only 16K tokens per minute, too small for a schema-heavy prompt |

At 2–5 calls per question, 20 RPD allows only 4–10 questions per day, which a reviewer can exhaust in one session.

**Decision.** `gemini-3.5-flash-lite` as the primary model, with `gemini-3.1-flash-lite` as the fallback through
`FallbackModel`. Each model has its own quota, so the pair gives ~1,000 requests per day and spreads load on 429s.
`gemini-4-hydrogen` is optional for a single heavy step (for example a long report), always with a lite fallback.
Every model name is configuration, not code.

**Why.** It fits the client's real constraint (free tier, few calls per query) instead of a benchmark ranking. The
lite models had the most quota and the best reliability in our measurements, and they are the fastest.

**Trade-offs.** Lite models reason less deeply than hydrogen or the 3.x flash models, so answer quality on complex
multi-step questions may be lower. Mitigations: deterministic work (SQL validation, PII masking, cost checks) moves
into code, golden-bucket examples carry the domain logic (design), and a reviewer with a paid key can switch the
primary model in config. `FallbackModel` is marked *experimental* in ADK 2.15.1; the exact version pin keeps its API
stable.

## D3. Query cost guard: dry run + `maximum_bytes_billed`

*Date: 2026-12-01. Status: accepted.*

**Context.** The agent writes SQL dynamically. A bad query (missing filter, `SELECT *` over large tables) can scan far
more data than needed. The brief requires self-correction "without inflating costs".

**Decision.** Two layers:
1. A dry run before every query. BigQuery reports the bytes the query would scan without running it. Queries above
   the configured limit are rejected before execution, and the agent is told why.
2. `maximum_bytes_billed` on every executed job, so BigQuery itself refuses a query that would exceed the cap, even
   if layer 1 is bypassed by a bug.

**Why.** Defense in depth. Layer 1 gives the agent an explainable, correctable failure. Layer 2 is a hard stop that
does not depend on our code being correct.

**Trade-offs.** One extra API round trip per query. The dry run itself is free. `thelook_ecommerce` is small (~45 MB),
so the cap matters here as a principle. A production warehouse would be terabytes.

---

## D4. Dependency injection: Dishka, confined to the composition root

*Date: 2026-12-01. Status: accepted.*

**Context.** The code follows Clean Architecture: domain rules in the center, adapters for BigQuery, Gemini, the
report store and traces at the edges, connected through ports (abstract base classes). Something has to build the
concrete adapters and hand them to the classes that need them, with two lifetimes: objects that live for the whole
process (clients, stores, config) and objects that live for one question (user context, trace context).

**Options considered.**

| Option | For | Against |
|---|---|---|
| Manual wiring (a function in `wiring.py`) | No dependency, fully explicit | Lifetimes, finalization and test overrides are hand-written; grows awkward as adapters multiply |
| Dishka | Explicit provider classes, `APP`/`REQUEST` scopes, async finalization, provider overrides for tests; small, typed, framework-agnostic | One more dependency; a DI container can look heavy for a CLI prototype |
| `dependency-injector` | Mature, widely known | Heavier API, container declarations leak into application code more easily |

**Decision.** Dishka (`dishka==1.10.1`), used **only** in the composition root (`wiring.py`, plus the CLI entry
point that opens the container).

**Why.** In Robert C. Martin's terms, `Main` is the dirtiest component: it knows every concrete class, creates them,
and plugs them into the policy. Everything else depends only on abstractions. Dishka gives that `Main` a declarative
shape (similar to `@Configuration`/`@Bean` in Spring) with explicit lifetimes, while the rest of the code stays plain
constructor injection. Because no other module imports Dishka, the framework can be replaced by manual wiring
without touching domain, agent or infra code ("don't marry the framework").

**How it fits ADK.** ADK, not Dishka, invokes tools. Tools are therefore methods on small classes (for example a
query tool that receives the SQL policy and the warehouse port in its constructor). Dishka builds those classes at
startup and the agent is assembled from them. Per-conversation data such as the user's allowed brands travels through
ADK session state, not through the container, because it changes with every conversation.

**Trade-offs.** An extra dependency and a concept reviewers may not expect in a CLI prototype. Mitigated by keeping
it to one module, with a short explanation in the code walkthrough.

---

## D5. Prompt caching: rely on Gemini implicit caching, order the prompt from static to volatile

*Date: 2026-12-01. Status: accepted.*

**Context.** Every step of a turn resends the system instruction, tool declarations and conversation history, so
input tokens grow with each step and each turn. Gemini offers two caching mechanisms:

- **Implicit caching** is automatic on Gemini 2.5 and newer. It matches the request prefix token by token, has no
  storage fee, and gives a 90% discount on Gemini 3 (95% on Gemini 4). It needs a prefix of at least 4,096 tokens
  on Gemini 3 and 4 models. Anything that differs early in the request (a timestamp, a reordered tool list, a
  changed thinking level) breaks the cache for everything after it.
- **Explicit caching** (ADK `ContextCacheConfig`) creates a named cache with a TTL and an hourly storage fee. It
  is not supported on Gemini 4 models.

**Measured (2026-12-01, free tier, `gemini-3.5-flash-lite`).** The system instruction plus one question is about
1,300 tokens. A 4-step turn sends about 10,400 input tokens in total. No tokens were served from cache, which is
consistent with the pricing page (context caching is not available on the free tier for Flash-Lite) and with the
first steps sitting below the 4,096-token minimum.

**Decision.**
- Rely on implicit caching. Do not configure explicit caching.
- Order every request from static to volatile: rules, schema and catalog notes first; date and user context last;
  the tool list fixed in content and order; no thinking-level changes within a conversation.
- Report input and cached tokens per turn, so the cache hit rate is a tracked metric.

**Why.** Implicit caching costs nothing to set up and is the only mechanism Gemini 4 supports. Explicit caching
adds a storage cost and a lifecycle to manage, for a static prefix that is currently below its minimum size anyway.
On a paid tier or Vertex AI, steps 2 and later of a multi-step turn and later turns of a session share long prefixes
and should hit the cache.

**Update (same day, larger sample).** Turn metrics over later runs show implicit caching does work on the free tier
for multi-step turns: 6,049 of 35,991 input tokens (~17%) were served from cache. The first measurement (0 cached)
was too small a sample; the earlier statement that Flash-Lite gets no caching on the free tier was wrong.

**Trade-offs.** Savings on the free tier are modest. The static prefix (~1,300 tokens) is too short to be shared across
users on its own. If retrieved golden-bucket examples are added to the prompt, they go after the static prefix and
before the user context, so they don't break it. A planned refinement: move the per-user context out of the system
instruction (ADK `static_instruction` for the fixed part, `instruction` for the per-user part), so the static prefix
is byte-identical across users.

---

## D6. Reasoning depth: `thinking_level = medium`

*Date: 2026-12-01. Status: accepted.*

**Context.** Flash-Lite models default to minimal thinking. Evaluation showed arithmetic errors in answers at that
level ($6.15 instead of $96.15; +$1,636.70 instead of +$1,637.00). A direct probe on a share calculation gave wrong
results at `minimal` on both lite models (41.77% and 41.2%, correct is 40.85%) and correct results at `medium`.

**Options considered.** `minimal` (default, fastest), `low`, `medium`, `high`. Reasoning depth is set as a
parameter, not with prose such as "think step by step".

**Measured.** Same 12 evaluation questions (dev + held-out), `minimal` vs `medium`:

| | minimal | medium |
|---|---|---|
| Derived numbers checked by hand | 2 known errors | all ~25 correct |
| Steps per analytic question | 2–5 | 2–5 (more often 3–5) |
| Latency, analytic questions | ~4–13 s | ~6–17 s |
| Behaviour | picks one metric definition silently | checks data bounds, shows alternative definitions (e.g. AOV over all orders vs. active orders) |

**Decision.** `medium` by default, configurable via `AGENT_THINKING_LEVEL`, fixed for the whole conversation.

**Why.** Correct numbers matter more than a few seconds: executives act on them. Latency stays within the client's
10–30 s target.

**Trade-offs.** More steps and tokens on analytic questions, which uses more of the free-tier 15 RPM. The fallback
model at `medium` was much slower in one probe (~49 s), so a fallback-served turn can be slow. The level is not
changed mid-conversation because that invalidates the implicit cache (D5).


---

## D7. Observability in the prototype: local metrics and traces, the ADK dev UI, no extra tracing backend

*Date: 2026-12-01. Status: accepted.*

**Context.** The brief asks to know when the agent fails and why, and to support deep-dive debugging of the
message exchange. ADK already emits OpenTelemetry spans for every agent run, model call and tool call.

**Options considered.**

| Option | What it adds |
|---|---|
| Turn metrics + local trace store + `retail-agent stats` / `trace` | Failure signals and p50/p95 across runs; one turn's messages joined with its span tree; persists across restarts |
| `adk web` (ADK's dev UI) on the CLI's session store | Every conversation, including those started in the CLI, event by event: messages, tool calls with SQL, results, state. Its trace tab covers runs made in that process |
| Arize Phoenix (self-hosted, Docker) | A graphical, persistent cross-run trace UI. Source-available (Elastic License 2.0), one more service to run |
| Langfuse (self-hosted) | Similar, MIT core, but five or six services (Postgres, ClickHouse, Redis, object storage) |

**Decision.** The first two. No additional tracing backend in the prototype.

**Why.** Together they cover both requirements, failure signals and deep dives, with no extra infrastructure for
reviewers to run. What a dedicated backend adds is a graphical cross-run trace UI, which the prototype does not need.

**Production.** Spans go to Cloud Trace and events to BigQuery Agent Analytics, with alerts in Cloud Monitoring
(HLD section 8, item 12). Because tracing is OpenTelemetry, any backend (Cloud Trace, Langfuse, Phoenix) is
attached through `OTEL_EXPORTER_OTLP_*` configuration, without code changes.

---

## D8. Step and retry budgets: 8 model calls per question with a soft last step, 2 consecutive retries

*Date: 2026-12-01. Status: accepted.*

**Context.** The client expects roughly 2–5 model calls per question (A7), and the free tier allows 15 requests per
minute. A budget too low cuts off legitimate multi-step analyses; too high lets a confused model loop. ADK's
`RunConfig.max_llm_calls` is a hard stop: it raises and discards everything the turn gathered.

**Options considered.**

| Option | Effect |
|---|---|
| Low hard cap (3–4) | Fits "2–5 calls" on paper, but fails comparisons and trend questions that need a correction step |
| Hard cap only | Simple; a turn that reaches it loses its partial work and the user gets nothing |
| Budget by question type | Needs a classifier call first, which spends the budget it is meant to save |
| **Hard cap with a soft last step** | The last allowed call cannot call tools, so the model answers with what it has; the hard cap stays as the backstop |

**Measured** (12 evaluation questions, medium thinking): 1–2 calls for overview and refused questions, 2–5 for most
analytic ones, 7 for the hardest quarter comparison. Several queries in one step run in parallel and count as one
call, so the budget counts reasoning steps, not queries.

**Decision.** 8 model calls per question (`AGENT_MAX_LLM_CALLS_PER_TURN`). On the 8th call `SoftBudgetPlugin` sets
function calling to `NONE`, keeping the tool declarations so the cached prefix is unchanged (D5), and adds a note
that this is the last step. Refused or invalid SQL may be corrected twice in a row per turn
(`AGENT_MAX_TOOL_RETRIES`, `ToolResultRetryPlugin`); a third consecutive failure tells the model to stop and explain.

**Why.** The budget sits above the measured distribution, so it never cuts a normal question, and the soft step turns
the rare long analysis into a partial answer instead of an error. Two retries cover the failures seen in practice
(one quoting or date-function fix); more retries rarely help and cost requests.

**Trade-offs.** A worst-case question uses 8 of the 15 requests per minute on the free tier. The counters live in the
process; with several instances in production they stay per turn, so no shared store is needed for them.
