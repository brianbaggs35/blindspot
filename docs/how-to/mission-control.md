# Mission control

One page for one mission, kept up to date as it works: **Agents → a mission → Mission control** (`/pentests/<id>/missions/<id>`). Anyone signed in can watch. Administrators can also steer.

## What the page shows

- **Status.** The mission's status, and whether the page is **Live**, **Reconnecting…**, **Paused while this tab is hidden** or **Finished**. The connection is written, so a person knows whether what they see is current.
- **What it has used.** Steps, tokens, cost and time against each cap of the mission, as a bar and in words (`850,000 of 1,000,000 (85%)`). A bar turns amber from 80% and red at 100%.
- **Review.** When a category is finished and the mission waits for you: its tests, how each ended and what the agent concluded, a link to the findings, and **Approve and continue**. See [Reviews between categories](agents.md#reviews-between-categories).
- **Waiting for you.** The steps that need a person: the test, the tool and its arguments. An administrator can **Approve** or **Deny** each one. A step still has to pass the scope guard and the permission policy again right before it runs, so saying yes here never skips them.
- **Plan.** What the commander said, then each category and each test with its status, tokens and cost.
- **Tool calls.** Every tool an agent asked for, newest first (the latest 100 are drawn): the test, the tool and its arguments, the status, and what the checks said.
- **Activity.** The mission's log as it is written, newest first (the latest 50).
- **Progress.** How many tests are done, running, waiting for a person or failed, the findings so far, and a "Right now" line for each working test that says in words what it is doing.
- **Pause, Resume and Cancel the mission**, for an administrator, as on the Agents page. Cancel stops a tool that is running at once.

## The kill switch

An administrator sees **Kill switch** at the top of the page. After asking, it:

1. turns the global kill switch on, which every tool call is checked against, so no tool starts for any mission, and
2. **stops the tools that are running now**: each one is killed with everything it started (the whole process group), by the launcher that started it.

A mission stops at its next step; its status says why and it can be resumed once the kill switch is off. While the switch is on, every viewer of the page sees a red notice, and an administrator can turn it off from there. Turning it on is in the audit log with how many running tools were stopped. If the launcher cannot be reached the switch is still on (nothing new starts) and the failure is in the server's log.

## How it stays live

The page opens one stream to `GET /api/events/missions/<id>` (server-sent events). The server gives each event of the mission in order, then each new one as it is written: a database trigger sends a notification for every event row, and the stream listens for them. A slow poll is kept as well, so a lost notification delays an update by seconds and never loses an event. A comment line is sent every 15 seconds so a proxy does not close a quiet stream, and an `end` event is sent once the mission is over and every event has been given.

- **Reconnecting.** If the stream drops, the page says **Reconnecting…**, waits 1, 2, 4, 8 and then 15 seconds between tries, and asks for the events after the last one it saw (`?after=`; the `Last-Event-ID` header works too). Nothing is shown twice and nothing is missed.
- **Nobody looking.** A tab that is hidden closes the stream and does no work at all (no timers, no requests). When it is shown again it reads the mission once and opens the stream from where it was.
- **The plan and the tool calls** are read again about 0.4 seconds after the last event of a burst, so a busy mission costs one read, not one per event.
- **Who may follow.** Anyone signed in. A mission that does not exist answers `404 mission_not_found`, and the page says so and does not retry.

## The API

| Request                                 | Who | What it does                                                                                                                                                                     |
| --------------------------------------- | --- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `GET /api/events/missions/{mission_id}` | any | The events of a mission as `text/event-stream`, after `?after=<id>` (default 0) or `Last-Event-ID`. Events are `mission` (the event, with its `id`) and `end` (`{"status": …}`). |

The other requests are the ones the Agents page uses: [Agents and missions](agents.md#api) and [Tools](tools.md) (`PUT /api/tools/policy/kill-switch`).
