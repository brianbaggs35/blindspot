# The overview

The overview is the page after sign-in. It answers "what matters now?" across every pentest, from one request, and keeps itself fresh while it is open.

## What it shows

| Card                | What it holds                                                                                                                                        |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Open findings       | New, confirmed and retest-needed findings by severity, and how many are fixed. Each severity has a count and a bar, so colour is never the only cue. |
| Coverage            | The share of the methodology tests that are done (passed, or with a finding) in the pentests that are in progress, overall and by category.          |
| Waiting for you     | Steps an agent asked to take that wait for a person to approve or deny them, newest wait first, with a link to the mission.                          |
| Missions            | Missions running now and the last few that ended, with their status and what they cost.                                                              |
| AI spend this month | The cost, tokens and calls this month and today, and each provider against its monthly budget.                                                       |
| Tools and providers | How many tools can run and how many AI providers are switched on, and each problem (a tool that cannot run, a provider at its budget) with a link.   |
| Latest findings     | The findings written last, across every pentest.                                                                                                     |

A tool that is turned off by choice is not a problem. A provider over its budget is.

When nothing has been tested yet the page leads with a welcome and a button to create the first pentest (administrators), or asks a viewer to ask an administrator.

## How it stays fresh

The page asks for `GET /api/dashboard` when it opens and again every 10 seconds while the tab is visible. A hidden tab does not ask; coming back to it asks at once. An answer that arrives after a newer request, or after you left the page, is dropped. If a refresh fails, what is on screen stays and a warning says it may be out of date; if the first request fails there is an error with **Try again**.

There is no push channel yet. When the app gets a global event stream the page can use it instead of asking on a timer.

## The API

`GET /api/dashboard` is open to every signed-in role and changes nothing. It returns:

- `generated_at` and `pentests` (`total`, `draft`, `active`)
- `posture` (`open_total`, `by_severity` with a key for every severity, `fixed`) and `recent_findings`
- `coverage` (`pentests`, `covered`, `total`, `categories`); tests marked not applicable are left out of the totals
- `missions` (`running`, `recent`), `approvals` (`total` and the oldest items) and `spend` (`month_cost_usd`, `today_cost_usd`, tokens, calls, `unpriced_calls` and `providers`)
- `problems` (`total`, the first `items` each with a `href`, `tools_ready`, `tools_total`, `providers_enabled`)

Amounts are decimal strings. Lists are short on purpose; the pages they link to have the rest.
