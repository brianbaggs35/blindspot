# AI usage

The **AI usage** page (System, in the menu) shows what the model calls used and cost: tokens, speed and an estimate of the money, by day, provider, model, agent and pentest, next to each provider's monthly budget. Everyone signed in can read it; an administrator can also download every call.

## What is recorded

Every call an agent or the chat makes to a model is added to a ledger as it happens (rows are only added, never changed): the provider and model, the agent (or the chat), the mission it belonged to, the tokens sent in, written, read from the cache, written to the cache (short and long) and spent thinking, how long it took, and its estimated cost.

The cost is an estimate: tokens times the price of the model (the catalogue price, or the one an administrator set on the model in **AI providers**). A model whose price is not known has tokens but no cost; the page counts those calls ("2 calls have no known price") and leaves them out of the money instead of guessing.

## What the page shows

- **Budgets this month.** Each provider that has a monthly budget, with what it has spent since the first of the month (UTC), as a bar and in words: _Within budget_, _Close to the limit_ (80% or more) or _Over budget_. A provider that is close or over also gets an alert that says what happens next, with a link to change the budget. With the **hard stop** on, calls to an over-budget provider are refused and the agents stop cleanly (see below); with it off they carry on and the page only warns.
- **Four numbers** for the range: estimated cost, calls, tokens (in, out and thinking) and the **cache hit rate** with the average time per call. The cache hit rate is the tokens read from the cache divided by everything sent in (new input plus cache reads plus cache writes); it shows a dash when nothing was sent.
- **Cost per day.** One bar per UTC day, quiet days included. Each day is also written for a screen reader, and the **Day** table has the same numbers.
- **Breakdown.** One table, cut by day, provider, model, agent or pentest, dearest first, with calls, input, output, cache read and write, cache hit rate, average latency and cost. A call that did not belong to a mission (a chat answer) shows under "Not tied to a pentest". A table shows its 50 dearest rows.

The range is 7, 30 or 90 days, ending today. The ledger is read when the page opens and when the range changes; there is no timer.

## Budgets stop the agents

Before each model call the provider's budget is checked. When the provider has a budget, the hard stop is on and this month's spend has reached it, the call is refused with `402 budget_exceeded` ("The monthly budget for ... is used up") before anything is sent. The mission engine treats that as a stop from outside: the mission halts, the test stays ready to carry on, and the mission's **stop reason** says which budget ran out, so the summary on the Missions card and the overview says why it stopped. Raise the budget or turn the hard stop off in **AI providers**, then resume the mission.

The per-mission and per-test budgets (steps, tokens, cost and time) are separate; they are set when a mission starts.

## Export

**Export CSV** (administrators) downloads the calls of the chosen range, newest first, up to 50,000 rows. The columns are `time`, `provider`, `model`, `agent`, `mission`, `pentest`, `input_tokens`, `output_tokens`, `thinking_tokens`, `cache_read_tokens`, `cache_write_tokens`, `cache_write_long_tokens`, `latency_ms` and `cost_usd` (empty when the price was not known). A cell that starts with `=`, `+`, `-` or `@` gets a leading apostrophe so a spreadsheet shows it as text instead of running it. Each export is written to the audit log as `usage.export` with the range and the row count. It names every agent and pentest, which is why it is for administrators only.

## The API

- `GET /api/usage?days=30` (any signed-in role, `days` 1 to 366): `since`, `until`, `days`, `month_start`, `totals`, `by_day` (every day), `by_provider`, `by_model`, `by_agent`, `by_pentest` (each a list of rows with a `key` and a `label`) and `budgets` (`provider_id`, `name`, `budget_usd`, `spent_usd`, `percent`, `state`, `hard_stop`). Every row has `calls`, `input_tokens`, `output_tokens`, `thinking_tokens`, `cache_read_tokens`, `cache_write_tokens` (short and long together), `cost_usd`, `unpriced_calls`, `avg_latency_ms` and `cache_hit_rate`.
- `GET /api/usage/export?days=30` (administrators): the CSV above.
