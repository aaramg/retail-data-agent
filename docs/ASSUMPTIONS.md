# Assumptions

Every assumption made without a confirmed answer from the client (Opsfleet) is recorded here. Status is either
*assumed* (our default, still open) or *confirmed (date)*. When an answer changes an assumption, the entry is updated,
not deleted, and the original default is kept for the record.

Answers below were given on 2026-12-01 by the project's PM assistant (Harry) and confirmed by Roi Hezkiyahu.

| ID | Topic | Assumption / answer | Status |
|---|---|---|---|
| A1 | User scope | Brand is the only access dimension. Each manager has one or more brands (`products.brand`) and can analyze only those. The CEO sees everything. The manager → brand mapping is a structure of our choice. Scope is enforced in the generated SQL, not in the prompt. | confirmed 2026-12-01 |
| A2 | Identity | Prototype: the CLI selects a user from a local profiles file (role, allowed brands). Production: the frontend sends a JWT carrying the user's scopes, and the agent enforces access from those claims. | confirmed 2026-12-01 |
| A3 | PII | Never shown and never sent to the LLM: `first_name`, `last_name`, `email`, `street_address`, `postal_code`, `latitude`, `longitude`, `user_geom` (exact coordinates). `city`, `state`, `country`, `age`, `gender`, `traffic_source` appear only in aggregates. Individual customers are referred to by `user_id` or a stable pseudonymous ID (salted hash) so follow-ups work. PII is masked before any data reaches the model. *Changed from our default*, which proposed display labels such as "Customer #1". | confirmed 2026-12-01 |
| A4 | "Client X" | Any entity named in a report (brand, category, …). The prototype treats it as a brand. | confirmed 2026-12-01 |
| A5 | Saved reports | A report is the question, the SQL and the answer. It is saved only on explicit request and is visible only to its author. Deletion requires a strict confirmation that lists the exact reports first, then a hard delete. SQLite in the prototype; production storage is described in the HLD. *Changed from our default*: no soft delete, and author-only visibility, not just author-only deletion. | confirmed 2026-12-01 |
| A6 | Revenue | Revenue = sum of `order_items.sale_price`, excluding cancelled and returned items. Every answer states the definition it used, and the user can override it. | confirmed 2026-12-01 |
| A7 | Test environment | Reviewers use their own GCP project, credentials and a **free-tier** Google AI Studio key. Target roughly 2–5 LLM calls per query. Use models with higher limits or spread load across models. The client expects `gemini-4-hydrogen` to hit free-tier rate limits. | confirmed 2026-12-01 |
| A8 | Scale | ~100 active managers per day, ~10 questions each (~1,000 questions/day), ~1 saved report per manager per day, ~1M new rows per day, few concurrent users. Latency target: 10–30 s for simple questions, 1–2 min for long reports. | confirmed 2026-12-01 |
| A9 | Golden bucket | Design-only. A small seeded set with retrieval is welcome but not required; design depth takes priority. | confirmed 2026-12-01 |
| A10 | Data freshness | `thelook_ecommerce` is regenerated daily (latest orders carry today's date), so evaluation queries use fixed date ranges. | observed 2026-12-01 |
| A11 | Tables | The agent may query only `orders`, `order_items`, `products`, `users`. `events` is out of scope for the prototype; the design doc lists its `ip_address` as PII. `inventory_items` and `distribution_centers` are also excluded. The table allowlist is configuration. | confirmed 2026-12-01 |
| A12 | Future-dated rows | `order_items` contains rows with `created_at` a few days in the future (1,512 rows up to 2026-12-04 on 2026-12-01), while `orders` contains none. This is a data-generator artifact. Period queries such as "so far this year" must be bounded by today. | observed 2026-12-01 |
