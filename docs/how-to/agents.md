# Agents and missions

A **mission** is one run of the agents over a pentest. This page covers how a mission is planned, what each agent does, what no agent can change, how a person steers and approves, and the API. The agents page and settings in the app come with a later ticket (BLI-21); this ticket builds the part that runs.

## Who does what

| Agent             | What it does                                                                                                  | Decided by       |
| ----------------- | ------------------------------------------------------------------------------------------------------------- | ---------------- |
| Mission Commander | Plans which tests run, and why some do not. The order is always the checklist's own, never reordered by risk. | Code             |
| Category agents   | Run their tests one at a time, in the checklist's order, and summarize what the tests found.                  | Code             |
| Test agents       | Work one test: ask for a tool, read what came back, ask again or finish with a verdict, findings and facts.   | A model          |
| Verifier          | Replays the request behind a finding and checks the result before the finding counts.                         | A model and code |

The model for test agents and the verifier is the one set for the **test-agent** role in the AI provider settings. If none is set, the mission stops with a clear message and carries on when one is chosen and the mission is resumed. The same happens when the provider cannot be reached or refuses the call (a wrong key, no credit, a rate limit, a model it does not have), so one broken setting never marks test after test as blocked. A request the provider cannot take (status 400, 413 or 422) costs only its own test. A finding the verifier could not check is kept and marked unverified.

## What a model can and cannot do

A model answers with one of two typed shapes: a tool request (`tool`, `values`, `why`) or a finish (`status`, `summary`, `findings`, `facts`). The shapes have no field for permission, scope or risk, and unknown fields are refused. The engine does the rest, on every request, whatever the model said:

1. The tool must be one the test's playbook names and one that can run here. A model is only offered those; a test none of whose tools can run is marked blocked, with the reason for each, without asking a model. Values must fit the tool's manifest (types, ranges, no unknown parameters).
2. The scope guard looks up every target address by address, and the permission policy decides `auto`, `ask` or `deny` for this role, tool and pentest. A kill switch and a pentest that is not running stop everything. A model's words never change these.
3. Only then does the step run, once. A step is written before it runs. A step that was running when the server stopped is marked **interrupted** on the next start and is never run again by the engine; the agent can ask for it again, visibly.
4. Tool output reaches the model only as a short account of the result (counts and titles), wrapped and escaped as data. The instructions tell the model to treat it as data, and nothing depends on it doing so.
5. A model may **raise** a test's verdict (a confirmed finding makes the test a finding even if the model said passed) but never lower one the evidence set. A finding at or above `verify_from` (medium by default) is replayed by the verifier; a finding the replay does not confirm is not counted. A test a person already settled on the checklist keeps the person's verdict; the agent's outcome is kept on the mission.

## Caps

Every cap is checked by code before each step, from the database, and can be raised when resuming:

| Cap                | Default | What happens at the cap                                  |
| ------------------ | ------- | -------------------------------------------------------- |
| `steps`            | 300     | The mission stops (resume with a higher cap to carry on) |
| `tokens`           | 2M      | The mission stops                                        |
| `cost_usd`         | 25      | The mission stops                                        |
| `seconds`          | 6 hours | The mission stops                                        |
| `steps_per_test`   | 12      | The test finishes as blocked and the others carry on     |
| `tokens_per_test`  | 120,000 | The test finishes as blocked                             |
| `seconds_per_test` | 900     | The test finishes as blocked                             |
| `concurrency`      | 1       | Kept for older missions; has no effect (see below)       |

A refused request still costs a step, so an agent cannot loop on refusals.

## Order

A pentest's checklist is done in order. By default the categories run one after the other as the methodology lists them (for WSTG: information gathering first), and each category's tests run one at a time in their listed order. An administrator can set another order for a methodology with _Execution order_ on the [Methodologies page](methodologies.md); it applies to missions deployed afterwards. The order matters because what an early test learns (pages, technologies, accounts, parameters) is what the later tests start from, through the facts the agents keep. Nothing is reordered by risk, and no test starts before the one ahead of it is done. A test that waits for a person to approve a step holds back the tests after it too; the mission pauses with "Waiting for a person to approve a step." and carries on, in the same order, after the answer. Tests the pentest's limit or the target rules out are skipped and the order carries on past them. `concurrency` is still accepted so older missions and clients keep working, and does nothing.

## Reviews between categories

A mission pauses after each category until a person has looked at what it found. _Pause for my review after each category_ in the deploy dialog is on unless it is switched off, and the API's `review` field is `true` unless it says otherwise. The mission says "Review the results of WSTG-INFO before WSTG-CONF starts." and its page shows that category's tests, how each ended and a link to the findings, with **Approve and continue**. Nothing from the next category runs before that, and a plain resume is refused (`409 review_waiting`). Cancelling the mission is the way to say no. The last category is not held, and neither is one where nothing ran.

## Approval

A step the policy answers `ask` for (active and intrusive tools by default) waits. The test shows as **waiting**, the other tests carry on, and when nothing else can run the mission pauses with "Waiting for a person to approve a step." An administrator approves or denies the step. An approved step is checked again right before it runs, so the scope, the kill switch and the policy still apply. A denied step is shown to the agent, which chooses something else. A replay for a finding never waits for approval and is not run when it would need one.

## Pause, resume, cancel, restart

- **Pause** takes effect before the next turn; the step in progress finishes. **Resume** carries on with the same plan and, if you give one, new caps.
- **Cancel** (**Stop the agents** on the pentest's page) ends the mission now. A tool that is running is stopped, what has not run is marked cancelled and a step that was running or waiting for approval is marked interrupted; what has run stays in the results.
- **The pentest's own Pause, Resume and Mark complete reach its agents.** Pausing the pentest pauses its mission ("The pentest was paused."), and resuming the pentest carries on only a mission that its own pause stopped, never one a person paused on purpose. Marking the pentest complete stops the mission as Cancel does.
- After a restart, missions that were running carry on from the database. Nothing is repeated.

## Where the tools run

The engine hands each checked call to an **executor**, which runs it on [the local runner or in Docker](tools.md), or in the app itself for a built-in analyzer, and keeps the output as evidence. The server starts its agents as soon as the database is ready. An installation with neither a tool launcher nor Docker has nothing to run tools on: `POST /missions` answers `409 no_runner` and nothing can start.

Starting a pentest does not start its agents: deploy them from the pentest's page. A running pentest with no mission says so there, with a button for administrators that opens the deploy dialog.

## What is kept

Every task (commander, categories, tests), step (request, verdict, result, note), event and fact is in the database. Each tool run is also an ordinary result of the pentest, with the agent role and the test on it. Facts are shared between tests: a test is shown the facts that match its subject (PostgreSQL full-text search), best first.

## API

Routes are under `/api/pentests/{id}/missions`. Everyone signed in may read; steering needs an administrator.

| Route                                                   | What it does                                                                                                |
| ------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `POST /missions/preview`                                | What a start would run and skip, its caps and its limit, before anyone confirms                             |
| `POST /missions`                                        | Plan and start a mission (the pentest must be running; one live mission at a time); needs `confirmed: true` |
| `GET /missions`                                         | The pentest's missions, newest first                                                                        |
| `GET /missions/{mid}`                                   | One mission with its tree of tasks                                                                          |
| `GET /missions/{mid}/steps`                             | Steps, filtered by `task` or `status` (`awaiting_approval` lists what waits for a person)                   |
| `GET /missions/{mid}/events`                            | The log after a cursor (`after`, `limit`); ask again with `next_after` to follow it live                    |
| `POST /missions/{mid}/pause`                            | Pause                                                                                                       |
| `POST /missions/{mid}/resume`                           | Resume, with optional new `budget`                                                                          |
| `POST /missions/{mid}/review/approve`                   | Accept the results of the category that waits; the mission then carries on                                  |
| `POST /missions/{mid}/cancel`                           | Cancel                                                                                                      |
| `POST /missions/{mid}/steps/{sid}/approve` and `…/deny` | Answer a step that waits                                                                                    |

Starting, pausing, resuming, cancelling and every approval are written to the audit log (`mission.*`).

## The Agents page and the pentest's agents

**Agents** (`/agents`, in the menu) shows the hierarchy for a methodology: the commander, a category agent for each category and a test agent for each test, as a tree or a grid, with search and a filter by risk. Each agent shows how many times it ran, its success rate, its cost per run and when it last ran, and whether it is working now. Everyone signed in can read it; its two other tabs are changed by administrators only.

- **Defaults and presets.** The caps a mission starts with when nobody picks others (steps, tokens, cost, time, tests at once, and the severity from which a finding is replayed). Three presets build on them: _Passive recon only_ (only tests that observe), _Safe full assessment_ (nothing intrusive) and _Deep dive (asks before intrusive steps)_ (longer runs; intrusive steps always wait for an administrator). A preset never goes past the pentest's own limit. A change is saved only when the server accepts it and is written to the audit log (`agents.budget`) with what changed.
- **Prompts.** The test agent and the verifier each start from a prompt. Version 0 is the text built into the app. An administrator adds a version; a version is never edited, so what an agent was told stays readable. One version is in use for new missions, and _Put back the built-in prompt_ returns to version 0. Two versions can be compared line by line. A mission records the versions it started with and keeps using them, so a change never reaches a mission that is running. Adding and choosing a version are audited (`agents.prompt_add`, `agents.prompt_activate`). A prompt is not what keeps a run safe: the scope guard, the permission policy and the caps are code and do not read it.

- **Techniques.** Switches for what the model of a test agent is shown or may ask for. They change nothing about what the engine allows: scope, risk and permissions are checked in code for every request, with a technique on or off. A change is audited (`agents.techniques`).
  - _Let an agent read an earlier result in more detail_ (off by default). An agent normally sees a short account of each step (counts and titles). With this on it may answer with a read request (a step number, an offset and a length of at most 4,000 characters) and gets that slice of the step's normalized result. It costs a step like any other, so it cannot go on for ever; a request for a step that has no result, or for a read, is refused. The raw output of a tool is never given to the model, because it can hold secrets. It is off by default because it sends more of what a tool found to the model provider.
  - _History shown to the model (tokens)_ (3,000 by default). The newest steps are shown in full while they fit; older ones fold into one line that names each step (its number, tool and how it ended), so an agent that may read back knows what it can ask for.

Whatever the techniques, an agent also gives each fact it learns a kind (a login path, a session scheme, a framework, a role, an endpoint, a WAF or other). A fact shown to another agent says its kind, how sure the agent was and which test learned it.

On a pentest, **Agents** (`/pentests/{id}/agents`, linked from the pentest page) deploys and follows missions. _Deploy agents_ asks for a preset and, if wanted, categories or single tests; then the caps (they start from the preset); then shows a review of what would happen (how many tests run and are skipped and why, how many are safe, active and intrusive, the tools, the most it may spend, and every target in scope) and asks for a confirmation that the scope is authorized. The server refuses a start that is not confirmed. A mission shows its tests, the steps waiting for approval (approve or deny), its log, its spend against its caps, and pause, resume, cancel and the review of a finished category.

## Scoring a mission on a known target

`GET /api/agents/evaluation-targets` lists five applications that are weak on purpose and that you run yourself: OWASP Juice Shop, DVWA, WebGoat, OWASP crAPI and VAmPI. Each has a list of weaknesses it is known to have, a lowest recall and a highest false-positive rate. An administrator can score a finished mission with `POST /api/agents/evaluations` (`mission_id`, `target`). It reads the findings the agents made and the verifier confirmed, and returns precision, recall, F1, the false-positive rate, the cost per test and which known weakness each finding matched, and says whether the mission met the bounds. A finding matches a weakness when it cites one of its WSTG tests or names it in its title. A finding that matches none counts as a false positive, though these applications can have real weaknesses nobody listed, so read the unmatched titles before drawing a conclusion. Scoring sends nothing to any target. Running a mission against one of these applications is done like any other mission, on a pentest whose scope is that application.

## Settings for one category, test or pentest

See [Agent Studio](agent-studio.md): what each agent is programmed with, and narrowing settings (tools, caps, instructions, model, temperature, asking a person at every step) for all test agents, a category, a test or one pentest, as versions that can be compared and rolled back.

## Not yet

Planning and re-planning inside a test, playbook skills, chaining of findings, probing that adapts to what a target answered, a run of the agents against the five applications in CI, a vector index of facts, and live streaming of the event log on the Agents page (it looks again every few seconds; [Mission control](mission-control.md) streams it). A thinking setting for a model, custom agents, and a launch estimate of cost beyond the caps are later work. The model and provider of each role are chosen in the AI providers settings.
