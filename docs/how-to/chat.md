# The chat

A side panel, open from the speech-bubble button in the app bar on every page. It answers questions about the pentest in the address (or, on a page that is not about one pentest, about the pentests there are) from Blindspot's own records, says which rows it used, and can offer one next step that you confirm yourself.

## What it answers from

For each question the server gathers a short list of rows and gives them to the model as **sources**, each with an id the model can cite:

| Id    | What it is                                        | Limit                                  |
| ----- | ------------------------------------------------- | -------------------------------------- |
| `P-n` | The pentest: name, box, status, scope             | one (or up to 10 with none open)       |
| `F-n` | A finding, by its own number (`F-7` is finding 7) | 15, the ones that use your words first |
| `R-n` | A tool result: title, tool, status, issue count   | 8, the same way                        |
| `M-n` | A mission: status, what it used, steps waiting    | the latest 4                           |

Only what a signed-in person may already read is gathered, and never what is sealed: raw tool output, evidence text and discovered credentials are not read at all. A model sees a few hundred characters of each description, not the whole record.

The model is told to put a source's id in square brackets after every statement that rests on it, such as `[F-7]`. The server then **checks every marker**: one that points at a row that was not given is taken out of the answer, and the page links only the rows that were really used. If the sources do not answer the question the model is told to say so.

## What a model cannot do

- **Its text is shown as text.** The page never turns an answer into HTML or markdown, so a model (or a target's own words quoted in a finding) cannot put markup, links or images on the page. An answer is cut at 6,000 characters and the page says so.
- **Everything it reads is data.** Sources and the conversation so far go to the model inside tags, escaped, and the instructions say they are data. That is a request and not the safeguard: a model can still be fooled, so it has no powers to be fooled into using. It cannot run a tool, change a pentest or reach a target.
- **It can only ask for one of four actions**: pause, resume or cancel a mission, or run a finding's test again. The request names a source it was shown; the server drops it unless that row can take that action right now (a mission that is running can be paused, one that is already over cannot) and the person asking is an administrator. What is left is shown as a card with a **Confirm** button. Pressing it sends the same request that the button on the Agents or Findings page sends, so the same checks, the same permission and the same audit-trail entry apply as if you had clicked there. Nothing is done until then.
- **Viewers can ask but are never offered an action.** The action is not even given to the model when a viewer asks.

## Models, cost and limits

- The model is the one set for the **Chat** role in the AI settings. With none set, the chat says so and points there.
- The provider's budget applies: a provider over a hard budget is not called. Every answer is one entry in the usage ledger with the agent `chat`, so it shows in the spend on the overview and the AI providers page.
- The conversation lives in the page. The server keeps nothing of it besides the ledger entry, so closing the page ends it and changing to another pentest starts a new one. At most 20 messages, 4,000 characters each and 16,000 in all are sent.
- The address of the provider is checked the same way as for the agents (no private networks unless it is a local Ollama).

## The API

`POST /api/chat` with `{ "pentest_id": "…" | null, "messages": [{ "role": "user" | "assistant", "content": "…" }, …] }`; the last message must be the person's question. Anyone signed in can use it. Problems that exist before the answer starts (no model, a budget, an unknown pentest) are ordinary error responses. After that the response is `text/event-stream`:

- `delta`: `{ "text": "…" }`, new text as it arrives.
- `done`: `{ "text", "citations": [{ "id", "label", "href" }], "action": null | { "kind", "label", "reason", "method", "path", "body" }, "tokens", "truncated" }`. The text here is the one to keep: it is the streamed text with unknown markers taken out.
- `error`: `{ "code", "message" }`. The reason a model failed stays in the server log.
