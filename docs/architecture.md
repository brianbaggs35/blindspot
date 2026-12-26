# Architecture

How Blindspot is put together. [The plan](PLAN.md) records why it was designed this way and what was still open; this page describes what is built.

## One container

```text
                  browser
                     │ https (TLS 1.3)
                ┌────▼────┐
                │  nginx  │  serves the web app, proxies /api
                └────┬────┘
          unix socket│
                ┌────▼──────────────────────────┐        ┌──────────────┐
                │ API (FastAPI)                 ├───────►│ AI providers │
                │ missions, chat, reports, CVEs │        └──────────────┘
                └───┬──────────────────┬────────┘
         unix socket│                  │unix socket
            ┌───────▼──────┐    ┌──────▼──────┐
            │ PostgreSQL 19│    │ tool runner │──► the tools, as their own user
            └──────────────┘    └─────────────┘
```

s6 keeps five services running: `nginx`, `api`, `postgres`, `toolrunner` and `certsync`, which swaps in a renewed certificate. Only nginx listens on the network. The API runs as `blindspot`, PostgreSQL as `postgres`, and security tools as `blindspot-tools`, which cannot read the app's secret key. The file system is read-only apart from the `data` volume and two in-memory folders. See [Running the container](how-to/container.md#how-it-is-locked-down).

Docker is optional. When it is connected, a tool can run in a new, locked-down container instead ([Docker](how-to/docker.md)).

## The code

| Folder                                 | What is in it                                                  |
| -------------------------------------- | -------------------------------------------------------------- |
| `frontend/`                            | The web app: Vue 3, Vuetify, TypeScript                        |
| `backend/app/auth`, `vault`            | Accounts, passkeys, sessions, the audit trail, sealed secrets  |
| `backend/app/methodology`, `pentests`  | Checklists as data; pentests, scope and the authorization gate |
| `backend/app/tools`                    | Manifests, the registry, the scope guard, permissions, runners |
| `backend/app/agents`, `studio`         | The mission engine and what each agent is programmed with      |
| `backend/app/results`, `findings`      | What tools returned, and what the team stands behind           |
| `backend/app/reports`, `chat`, `cve`   | Reports, the assistant, CVE enrichment                         |
| `backend/app/ai`, `usage`              | Provider adapters, prompt caching, the spend ledger            |
| `backend/app/db`, `backend/migrations` | The tables, migrations and live events                         |
| `docker/`, `Dockerfile`                | The image, the services, nginx and the entrypoint              |

## How a mission runs

1. The engine plans one test agent for each test of the pentest's methodology, grouped by category. The commander and the category agents are ordinary code.
2. A test agent asks its model for **one** tool run, or for the end of its test.
3. The engine checks the request: the tool's manifest builds the argument list, then the scope guard, the permission policy, the caps and the kill switch must all allow it. A step that needs a person waits for one.
4. The tool runs, locally or in a container. Its output is parsed into one result shape and stored; the model sees a short account of it, not the raw output.
5. When the test ends, a finding is replayed and a second model, the verifier, checks it before it counts as confirmed.

What a model reads is data, never instructions, and nothing a model says can widen a scope, a permission or a cap. See [Agents and missions](how-to/agents.md) and [the agent reference](reference/agents.md).

## Where data lives and what leaves

Everything is in PostgreSQL and the `data` volume on your machine; stored secrets are sealed with a key ([Secrets](how-to/secrets.md)). What goes out:

- **Targets** in a pentest's scope, when tools run.
- **The AI provider** you choose: briefs, accounts of tool results, facts, findings for the assistant, and pieces of source code only when the pentest allows it. With Ollama on your own network nothing goes to a third party.
- **Public vulnerability services** (NVD, OSV, CIRCL, CISA, EPSS): CVE ids, product names and versions.
- **Some tools' own services**, such as rule sets and vulnerability databases ([source-code tools](how-to/tools.md#source-code-tools-white-box)), and Docker registries when an image is pulled.
- **Let's Encrypt and your DNS provider**, if the setup wizard gets your certificate.

## Changing it

[Development](how-to/development.md) runs it from source, [Contributing](how-to/contributing.md) has the rules and [Continuous integration](how-to/ci.md) says what must pass.
