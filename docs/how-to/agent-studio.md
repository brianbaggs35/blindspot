# Agent Studio

Agent Studio shows exactly what each agent is programmed with, where every value comes from, and lets an administrator **narrow** what a test agent may do, at four levels, as versions that can be compared and rolled back. Open it from **Agents → Open Agent Studio**, or at `/agents/studio`. Anyone signed in can read it; only an administrator can change anything.

## What an agent is programmed with

Pick a methodology, then the agent: the Mission Commander, a category agent or a test agent. Optionally pick a pentest to see the agent as that pentest would run it.

- The **Mission Commander** and the **category agents** are ordinary code, not models. Studio says what each does, and shows no prompt, model or tool list, because there is none.
- A **test agent** is a model asked one turn at a time. Studio shows its system prompt (and the version in force), the instructions added by Studio at each level, the tools its playbook names (with each tool's risk, whether it runs on its own, asks a person first or never runs, and whether it is installed on this machine), the model it would use and where that choice came from, its caps, what it reads and writes in memory, the playbook of its test (objectives, steps by risk, evidence, pass and fail), and the shape its answers must have.

## Where each value comes from

The **Settings** tab lists each value with the level it comes from: built in, the methodology, the default caps, all test agents, the category, the test, or the pentest. The levels are applied in that order, and each can only narrow what the one above allows:

| Setting                         | How a lower level may change it                                                                           |
| ------------------------------- | --------------------------------------------------------------------------------------------------------- |
| Tools it may ask for            | Only a subset of what the level above allows                                                              |
| Steps, tokens, seconds          | Only lower or equal (steps 1 to 200, tokens at least 1,000, seconds 5 to 86,400)                          |
| A person says yes to every step | Only on: an agent can be made to ask more, never less                                                     |
| Added instructions              | Added after the built-in prompt and the methodology's guidance, never in place of them (4,000 characters) |
| Model, temperature              | The most specific level wins; the model must be one that is switched on                                   |

A setting for scope, the permission policy, the kill switch, the risk limit, destructive tests or approvals is **refused** with a `403`, and the attempt is written to the audit log (`agent.config.refused`). Nothing a person types here can widen what an agent may do: the scope guard, the permission policy, the caps and the kill switch are checked by code on every request, whatever is set here.

## Changing a setting

1. Choose the **level** (all test agents, the category, the test, or one pentest).
2. Change the fields, then press **Review the change**. The server says what would change and whether it would be refused, and saves nothing.
3. Press **Save as a new version**. It is only enabled for the change that was just reviewed, and a note can be added.

Every save adds a version; nothing is overwritten. The newest is in force. A saved change goes to the audit log with its diff (`agent.config.save`).

A change applies to tests that **start after** the save. A test that is running keeps the settings it started with. A value that was valid when saved but is wider than its level above now (because that level was narrowed later) is cut down when a test starts, so a stored value is never trusted past its parent.

## Versions

The **Versions** tab lists every version with who saved it, when and the note, marks the one in force, and compares any two (0 means nothing set). **Roll back** adds an older version again as the newest version (a copy, with the note "Rolled back to version N") and checks it like a new setting, so a rollback that would now widen what a narrowed level allows is refused and logged.

## Dry run

The **Dry run** tab builds the first request a test agent would send on a pentest, with every setting in it, without calling a model and without running a tool. It shows the system prompt, the request, the tools, the model, the temperature and the steps left.

## API

All under `/api/agents/studio`:

| Request                                           | What it does                                                              |
| ------------------------------------------------- | ------------------------------------------------------------------------- |
| `GET /agent?kind=&ref=&methodology=&pentest=`     | What an agent is programmed with                                          |
| `GET /config/{level}/{key}?methodology=`          | What is set at a level, with every version                                |
| `POST /config/{level}/{key}/preview`              | What saving would change, and whether it would be refused (administrator) |
| `PUT /config/{level}/{key}`                       | Save the next version (administrator)                                     |
| `POST /config/{level}/{key}/rollback`             | Add an older version again (administrator)                                |
| `GET /config/{level}/{key}/compare?older=&newer=` | What differs between two versions                                         |
| `POST /dry-run`                                   | The first request of a test on a pentest                                  |

The levels are `all` (key `*`), `category` (a category id), `test` (a test id) and `pentest` (a pentest's id).

## Not yet

Many tools that the methodology's playbooks name are not installed on this machine yet, and Studio says so ("Not installed") instead of hiding them. Studio changes how agents are told to work and what they may use; it cannot give an agent a tool that is not installed.
