<p align="center">
  <img src="docs/assets/logo.svg" alt="Blindspot: find what you cannot see" width="420">
</p>

# Blindspot

Blindspot is a self-hosted platform for **web application penetration testing with AI agents**. It follows the [OWASP Web Security Testing Guide](https://owasp.org/www-project-web-security-testing-guide/) (WSTG) test by test, shows you what has and has not been tested, and explains every result in plain language, with the raw tool output one click away for experts.

> **Use Blindspot only on systems you own or have written permission to test.** It can launch real attacks. The authors accept no liability for misuse. Read the [terms of use](DISCLAIMER.md) and the [acceptable use](ACCEPTABLE_USE.md) page; the app asks everyone to accept the terms before they can use it.

## Quick start

You need Docker with Compose 2.24 or newer.

```sh
git clone https://github.com/brianbaggs35/blindspot.git
cd blindspot
docker compose up -d
docker compose logs blindspot | grep "setup code"
```

Open `https://localhost`, accept the warning about the self-signed certificate, and enter the setup code to make the first administrator. If ports 443 or 80 are taken, copy `.env.example` to `.env` and set others. Then follow the [user guide](docs/user-guide.md); the [administrator guide](docs/admin-guide.md) covers backups and upgrades. The image is several GB, because the security tools are in it.

## Screenshots

|                                                                |                                                                 |
| -------------------------------------------------------------- | --------------------------------------------------------------- |
| ![The overview](docs/assets/screenshots/overview.png)          | ![A pentest's checklist](docs/assets/screenshots/checklist.png) |
| ![Findings of a pentest](docs/assets/screenshots/findings.png) | ![The tools page](docs/assets/screenshots/tools.png)            |

## What it does

- **Runs a whole pentest**: black box, grey box or white box (a white-box pentest takes the client's code, which stays on this machine, and reads it with Semgrep, Gitleaks, Trivy and others), with a form for scope, access, rules of engagement, written authorization and contacts.
- **Agents that mirror the methodology**: a Mission Commander, one agent for each WSTG category (`WSTG-INFO`, `WSTG-ATHN`, ...) and one sub-agent for each test (`WSTG-INFO-01`, ...). Other methodologies plug in as data.
- **Mission Control**: follow a mission live, with its plan, tool calls, spend, approvals and a kill switch.
- **Security tools behind one checked path**: Nmap, Nuclei, ffuf, sqlmap and more, sandboxed, permissioned and held to the scope, with an optional Docker runner for stronger isolation.
- **Results anyone can read**: friendly, technical and raw views; findings rated with CVSS and linked to CVEs with EPSS and CISA KEV priority; reports as PDF, HTML, Markdown or JSON.
- **Your choice of AI**: Anthropic, OpenAI and Ollama (local and cloud), with prompt caching and token and cost tracking for each agent and run.
- **Secure by design**: one hardened container (nginx with TLS, API, PostgreSQL 18 on a unix socket), passkey sign-in, secrets encrypted at rest.

The current version is 0.0.6, an early release: see the [changelog](CHANGELOG.md). Work is tracked on the BLI board in Jira, one ticket for each pull request.

## HTTPS certificate

Blindspot starts with a self-signed certificate, so the browser warns once. There are two ways to use a real one.

**Drop your own into `certs/`.** Copy the certificate and its key into the `certs` folder next to `compose.yaml`, under the names Let's Encrypt gives them:

```sh
sudo cp -L /etc/letsencrypt/live/blindspot.example.com/fullchain.pem certs/
sudo cp -L /etc/letsencrypt/live/blindspot.example.com/privkey.pem certs/
docker compose up -d
```

A running Blindspot picks up a new or renewed pair within about 15 seconds, with no restart. Use `cp -L`, because the files in `/etc/letsencrypt/live` are links that lead nowhere inside the container. A certificate in `certs/` wins over any other. [More about it](docs/how-to/container.md#your-own-certificate).

**Or let the setup wizard get one** from Let's Encrypt through your DNS provider, and renew it for you. See [Setup wizard and HTTPS](docs/how-to/setup.md). Skipped it? Administrators can issue and renew the certificate later, from the Status page.

## Docker-mode tools (optional)

To let Blindspot use Docker on the host, mount its socket and give the container the socket's group (`stat -c %g /var/run/docker.sock`) with compose's `group_add`. The lines are in `compose.yaml`, commented out, and [Docker](docs/how-to/docker.md#mounting-the-socket) walks through them, including the safer choice of a socket proxy. A tool that ships with Blindspot then runs in a new, locked-down container of Blindspot's own image, and the Tools page can download the official images of OWASP ZAP and Nikto.

## Documentation

|                                                                 |                                                                                                                                                   |
| --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| [User guide](docs/user-guide.md)                                | Running a pentest, from signing in to the report                                                                                                  |
| [Administrator guide](docs/admin-guide.md)                      | Install, providers, tools, people, secrets, backups, restore and upgrades                                                                         |
| [Architecture](docs/architecture.md)                            | How the container, the code and a mission fit together, and what leaves the machine                                                               |
| [Agent reference](docs/reference/agents.md)                     | What every agent is told, may use and is limited by (generated from the code)                                                                     |
| [Tool reference](docs/reference/tools.md)                       | Every tool, its risk, parameters and licence (generated from the registry)                                                                        |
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
| [Reports](docs/how-to/reports.md)                               | Writing a report, its versions, templates, export formats and the API                                                                             |
| [Source code](docs/how-to/source-code.md)                       | Importing a white-box pentest's code, what reads it and what may reach the AI                                                                     |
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

## Contributing

Every change starts with a Jira ticket on the BLI board. Branch names, commit subjects and PR titles start with the ticket key, for example `BLI-5-scaffold`, and commit messages are a single line such as `BLI-5 Scaffold backend and frontend`. The full rules, and what CI checks, are in [Contributing](docs/how-to/contributing.md).

## License

Blindspot is released under the [Apache License 2.0](LICENSE).
