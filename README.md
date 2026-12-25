<p align="center">
  <img src="docs/assets/logo.svg" alt="Blindspot: find what you cannot see" width="420">
</p>

# Blindspot

Blindspot is a self-hosted platform for **web application penetration testing with AI agents**. It follows the [OWASP Web Security Testing Guide](https://owasp.org/www-project-web-security-testing-guide/) (WSTG) test by test, shows you what has and has not been tested, and explains every result in plain language, with the raw tool output one click away for experts.

> **Use Blindspot only on systems you own or have written permission to test.** It can launch real attacks. The authors accept no liability for misuse. Read the [terms of use](DISCLAIMER.md) and the [acceptable use](ACCEPTABLE_USE.md) page; the app asks everyone to accept the terms before they can use it.

## Status

**Version 0.0.5, the tool runner and the agents.** The container, sign-in, the secrets vault, the AI provider settings, the methodology engine with the WSTG checklist, pentests with their authorization gate and checklist, the tool registry with its scope guard and permission policy, the core tool pack, results, the agent runtime and Agents page, findings and the Tools page are built. The local tool runner, mission control, the chat, the overview, CVE enrichment, white-box testing, Agent Studio and the setup wizard are built too. See the [changelog](CHANGELOG.md) and [the plan](docs/PLAN.md); work is tracked on the BLI board in Jira, one ticket per pull request, as a stack of pull requests that can be merged in order.

## What it will do

- **Run a whole pentest**: black box, grey box or white box (a white-box pentest takes the client's code, which stays on this machine, and reads it with Semgrep, Gitleaks, Trivy and others), with a guided form for scope, access, rules of engagement, written authorization and contacts.
- **Agents that mirror the methodology**: a Mission Commander, one agent per WSTG category (`WSTG-INFO`, `WSTG-ATHN`, ...), one sub-agent per test (`WSTG-INFO-01`, ...). Other methodologies (PTES, OSSTMM, ASVS) plug in as data.
- **Mission Control**: a live command center with a "blindspot radar" of what is untested, an attack-surface graph, an event stream, approvals, and an emergency stop.
- **Any security tool, safely**: nmap, nuclei, ffuf, sqlmap and more behind one sandboxed, permissioned, scope-checked path, with an optional Docker runner for stronger isolation.
- **Results anyone can read**: friendly, technical and raw views; findings linked to CVEs with EPSS and CISA KEV priority.
- **Your choice of AI**: Anthropic, OpenAI, and Ollama (local and cloud), with prompt caching, token and cost tracking per agent and per run.
- **Secure by design**: one hardened container (nginx with TLS, API, PostgreSQL 18 on a unix socket), passkey sign-in, secrets encrypted at rest.

## HTTPS certificate

Blindspot starts with a self-signed certificate, so the browser warns once. There are two ways to use a real one.

**Drop your own into `certs/`.** Copy the certificate and its key into the `certs` folder next to `compose.yaml`, under the names Let's Encrypt gives them:

```sh
sudo cp -L /etc/letsencrypt/live/blindspot.example.com/fullchain.pem certs/
sudo cp -L /etc/letsencrypt/live/blindspot.example.com/privkey.pem certs/
docker compose up -d
```

A running Blindspot picks up a new or renewed pair within about 15 seconds, with no restart. Use `cp -L`, because the files in `/etc/letsencrypt/live` are links that lead nowhere inside the container. A certificate in `certs/` wins over any other. [More about it](docs/how-to/container.md#your-own-certificate).

**Or let the setup wizard get one** from Let's Encrypt through your DNS provider, and renew it for you. See [Setup wizard and HTTPS](docs/how-to/setup.md).

## Docker-mode tools (optional)

To let Blindspot use Docker on the host, mount its socket and give the container the socket's group (`stat -c %g /var/run/docker.sock`) with compose's `group_add`. The lines are in `compose.yaml`, commented out, and [Docker](docs/how-to/docker.md#mounting-the-socket) walks through them, including the safer choice of a socket proxy. A tool that ships with Blindspot then runs in a new, locked-down container of Blindspot's own image, and the Tools page can download the official images of OWASP ZAP and Nikto.

## Documentation

|                                                                 |                                                                                                                                                   |
| --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| [Changelog](CHANGELOG.md)                                       | What changed in each version                                                                                                                      |
| [Contributing](docs/how-to/contributing.md)                     | Tickets, branch names, one-line commits, stacked pull requests, what must pass and how to release                                                 |
| [Continuous integration](docs/how-to/ci.md)                     | Every CI workflow and check, how to run them locally, branch protection setup                                                                     |
| [Running the container](docs/how-to/container.md)               | Start it, ports, certificates, what is stored where, and how it is locked down                                                                    |
| [The database](docs/how-to/database.md)                         | The socket, the shared columns, sessions, migrations and how to add a table                                                                       |
| [Setup wizard and HTTPS](docs/how-to/setup.md)                  | The first-run wizard, the Let's Encrypt certificate through your DNS provider, the `.env` keys, renewal and the API                               |
| [Accounts and sign-in](docs/how-to/accounts.md)                 | First-run setup, passwords, sessions, roles, lockout, CSRF and the audit trail                                                                    |
| [Secrets and the vault](docs/how-to/secrets.md)                 | How credentials are sealed, the app secret key, rotating it, and what logs never show                                                             |
| [AI providers and spend](docs/how-to/ai-providers.md)           | Provider kinds, sealed keys, the address guard, test and fetch models, prompt caching, prices and budgets                                         |
| [Methodologies](docs/how-to/methodologies.md)                   | WSTG import, playbooks, adding a methodology as files, reviewed updates and the API                                                               |
| [Pentests](docs/how-to/pentests.md)                             | What a pentest holds, how scope is written and compiled, clone, trash, export and the API                                                         |
| [The app shell](docs/how-to/app-shell.md)                       | The look, the menu, the command palette, effects, sign-in and account pages, users and the audit log                                              |
| [Tools](docs/how-to/tools.md)                                   | Tool manifests, safe command lines, the registry, the core tool pack, parsers, the scope guard, permissions, where tools run and the API          |
| [Docker](docs/how-to/docker.md)                                 | Connecting Docker, which images may run, what a tool container may be, pulls and their failures                                                   |
| [Results](docs/how-to/results.md)                               | What a result holds, the friendly, technical and raw views, sealed credentials, import and the API                                                |
| [Agents and missions](docs/how-to/agents.md)                    | How a mission is planned and run, what no model can change, caps, approval, pause and cancel, and the API                                         |
| [Agent Studio](docs/how-to/agent-studio.md)                     | What each agent is programmed with, where each setting comes from, narrowing it at four levels, versions, rollback and the dry run                |
| [Findings](docs/how-to/findings.md)                             | What a finding holds, CVSS rating, statuses, evidence and sealing, merging, import and export, and the API                                        |
| [The overview](docs/how-to/dashboard.md)                        | The page after sign-in: open findings, coverage, missions, approvals, AI spend and problems, and how it refreshes                                 |
| [The status page](docs/how-to/status.md)                        | Whether each part of the installation works, and the versions it runs                                                                             |
| [AI usage](docs/how-to/usage.md)                                | Tokens, cache hit rate, speed and estimated cost by day, provider, model, agent and pentest; provider budgets and alerts; the CSV export          |
| [CVE enrichment](docs/how-to/cves.md)                           | CVSS, known exploitation (CISA KEV) and EPSS for a finding's CVEs from NVD, OSV and CIRCL, the cache that works offline, the NVD key, and the API |
| [The chat](docs/how-to/chat.md)                                 | The assistant panel: what it answers from, citations, the actions it can offer and how they are confirmed, cost and the API                       |
| [Mission control](docs/how-to/mission-control.md)               | Following a mission live: plan, tool calls, caps used, approvals, the kill switch that stops running tools, and how the stream reconnects         |
| [Terms and warnings](docs/how-to/terms.md)                      | The terms of use screen, how acceptance is kept and enforced, and the legal files in the repository                                               |
| [Platform plan](docs/PLAN.md)                                   | Architecture, agents, tools, security, UI, CI, the PR stack and open questions                                                                    |
| [Agent framework comparison](docs/research/agent-frameworks.md) | Why Pydantic AI, and what else was considered                                                                                                     |
| [How pentest agents are built](docs/research/pentest-agents.md) | What open-source projects do, and what Blindspot borrows                                                                                          |
| [WSTG tool map](docs/research/wstg-tool-map.md)                 | Every one of the 133 WSTG tests mapped to verified tools, plus the tools rejected as stale                                                        |
| [Models and pricing](docs/research/models-and-pricing.md)       | Verified model IDs, prices and caching rules for Anthropic, OpenAI and Ollama                                                                     |

How-to guides (quick start, running your first pentest, providers, operations) are added to `docs/` with the features they describe.

## Contributing

Every change starts with a Jira ticket on the BLI board. Branch names, commit subjects and PR titles start with the ticket key, for example `BLI-5-scaffold`, and commit messages are a single line such as `BLI-5 Scaffold backend and frontend`. The full rules, and what CI checks, are in [Contributing](docs/how-to/contributing.md).

## License

Blindspot is released under the [Apache License 2.0](LICENSE).
