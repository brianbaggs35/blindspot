# Changelog

All notable changes to Blindspot are written here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

How a release is made, and what to update with it, is in [Contributing](docs/how-to/contributing.md#releases).

## [Unreleased]

## [0.0.9] - 2026-12-30

The ninth version.

### Changed

- The packages Blindspot is built from are updated: FastAPI 0.170.4, Pydantic AI 2.85.0, HTTPX2 2.18.4 and SSLyze 7.1.0, and in the image Checkov 3.4.20, Ruby 4.1 (which runs WhatWeb) and newer patch releases of the libraries the Go tools are built with. TypeScript stays on 6.0.3.

### Fixed

- The padding oracle check keeps reading standard Base64 ciphertexts correctly on coming Python versions, which would otherwise have dropped every `+` and `/` without saying so.
- Agent Studio lists the chosen methodology's agents after you switch methodology, and no longer loads without end when you clear the pentest while looking at the pentest level.

### Security

- Trivy is built with the OpenTelemetry exporters 1.48.0, which fix a flaw that could write exporter headers, credentials among them, into logs (CVE-2026-162195).

## [0.0.8] - 2026-12-28

The eighth version.

### Changed

- The packages Blindspot is built from are updated: FastAPI 0.169.1, Maven 3.10 for the ysoserial build, and newer patch releases of the libraries the Go tools are built with. TypeScript stays on 6.0.3.

### Security

- The `github.com/docker/docker` library, with flaws that have no fixed release, is no longer listed for Trivy. Only Trivy's own tests use it, so it was never in the program Blindspot builds.
- Pillow, whose `ImageMath` flaw has no fixed release yet, is no longer installed. The PDF reports hold no images, so nothing needed it.
- A program given by its full path, for a custom tool or a tool's own setting, now has to be under `/usr`, `/bin`, `/sbin` or `/opt`. Before, Blindspot would look at, and run, an executable anywhere in the container. If you mounted your own tools somewhere else, mount them under `/opt` (for example `/opt/custom-tools`) and change the path. This also closes the two CodeQL "uncontrolled data used in path expression" alerts.

## [0.0.7] - 2026-12-27

The seventh version.

### Added

- **Custom tools** have their own pages, reached from the Tools page: a list, a page for each tool (how it runs, the command it makes and a preview of it), and a form that sets everything about it, including the category it is for. A tool runs from a Docker image or from a program you mount into the Blindspot container. An image named as `owner/tool:latest` is pinned to its digest and downloaded for you.
- Seven programs that were already in the image but that no agent could run are wired up: Dalfox (cross-site scripting), commix (command injection), SSTImap (server-side template injection), Schemathesis (API fuzzing from its own schema), graphw00f (GraphQL engine fingerprinting), theHarvester (public records search) and Retire.js (known-vulnerable JavaScript libraries).

### Changed

- Tools are grouped into the categories of the OWASP WSTG, in its order, with vulnerability scanners and source code analysis after them, and a custom tool can be filed under any of them. The old `input` category is now `injection`, and several tools moved to the category their tests belong to.
- The packages Blindspot is built from are updated: FastAPI 0.169.0, the web app's fonts and type checker, and in the image Dalfox 3.4.0 (rewritten upstream in Rust, so it is now built from source with Cargo), Checkov 3.4.18, the Nuclei templates 10.5.5 and the Go libraries the Go tools are built with. TypeScript stays on 6.0.3.

### Security

- The `glob` and `minimatch` releases the web app's test tools pulled in had known flaws; both are raised to fixed ones.

### Fixed

- A custom tool now runs where its definition says (its image in Docker, its path in the container), whatever the default for all tools prefers. Only **Docker only** overrules it.
- A test's tools are shown by name. A tool the methodology names that agents cannot run yet, such as THC Hydra or SearXNG, now says what it is and why it is not available, instead of only its id. Agents are told the same.
- Choosing a default model on the AI providers page now shows it in the dropdown right away. Before, the dropdown kept its old value, or stayed empty, until the page was loaded again. A default whose model or provider was turned off is named too.

## [0.0.6] - 2026-12-26

The sixth version.

### Added

- Administrators can issue, replace and renew the Let's Encrypt certificate at any time, not only in the setup wizard, and set whether and how early it renews by itself. The HTTPS certificate card on the Status page links to it. See [The certificate page](docs/how-to/setup.md#after-setup-the-certificate-page).
- WhatWeb and Wapiti are in the image, so they run with nothing to install. Before, the Tools page asked for them to be installed inside the container, which a restart would have undone. See [Tools](docs/how-to/tools.md#engines-and-their-licences).

### Changed

- The database is PostgreSQL 19. **A data volume made by 0.0.5 or earlier cannot be opened and is not converted:** keep running that version, or remove the volume with `make delete`, which deletes its data. See [Restarts and upgrades](docs/how-to/container.md#restarts-and-upgrades).
- The packages Blindspot is built from are updated: the web app's and the API's libraries, the actions and linters CI runs, and in the image Dalfox 2.13.2, Commix 4.2, Checkov 3.4.17, sqlmap 1.10.12 (now from its own release rather than Wolfi, which builds it for an older Python) and the Go libraries the Go tools are built with. The image and CI move to Python 3.15.3. TypeScript stays on 6.0.3.

### Fixed

- The Status page of an image built from source says the version of the code instead of `dev`.
- ysoserial in the image builds payloads again: most gadget chains built nothing on a current Java, so it now runs on Java 8.
- Loading spinners, in buttons too, are announced by screen readers as "Loading" instead of an unnamed progress bar.

## [0.0.5] - 2026-12-23

The fifth version.

### Added

- A Status page in the menu says whether each part of the installation works (API, database, disk, agents, AI providers, tool launcher, Docker, tools, CVE data and certificate) and lists the versions it runs. See [The status page](docs/how-to/status.md).
- Administrators can set the order the agents work in, category by category and test by test, with _Execution order_ on the Methodologies page. It starts as the checklist's own order. See [Agents and missions](docs/how-to/agents.md#order).
- A running pentest with no agents says so and offers to deploy them, and a mission that stopped says why.
- Reviewing a methodology update shows every value that changes, before and after, with a summary and a warning when it would go back to an earlier version.
- The tools of a test are picked from a list and put in the order the agent uses them.
- Choosing an entry in the audit log opens everything about it: the full details, who did it and their role now, the address and browser, what it was about by name with a link to its page, and the record as JSON.
- A mission pauses after each category until you have looked at its results and approved them. It is on unless you switch it off when deploying. See [Reviews between categories](docs/how-to/agents.md#reviews-between-categories).
- Tools that ship with Blindspot run in Docker from Blindspot's own image, at the version you have installed, and an administrator can name another image by its digest. Before, no tool could run in Docker. See [Which images may run](docs/how-to/docker.md#which-images-may-run).
- Gitleaks, Grype, OSV-Scanner, Semgrep, Syft, Trivy, TruffleHog and Nuclei (with its templates) are in the image and run with nothing to install. This makes the image considerably larger, and Trivy and Grype download several GB of databases into the data volume on their first run.
- The Tools page groups tools by what they test, gives the steps to connect Docker when none answers, and downloads the pinned official images of OWASP ZAP and Nikto with a button. See [Tools](docs/how-to/tools.md#the-tools-page-where-a-tool-runs-and-its-limits).
- A user guide, an administrator guide with backup, restore and upgrade steps, an architecture page, a guide to reports, and agent and tool references generated from the code. See [the documentation list](README.md#documentation).
- Your own certificate: put `fullchain.pem` and `privkey.pem` in the `certs` folder next to `compose.yaml`. A running Blindspot picks up a new or renewed pair with no restart. See [Your own certificate](docs/how-to/container.md#your-own-certificate).

### Changed

- Frontend, backend and image packages brought up to date, among them Vue 3.5.48, Vuetify 4.4.2, Vite 8.4.5, FastAPI 0.168.4, uvicorn 0.58.0, Pydantic AI 2.84.0, Playwright 1.66.1, Python 3.14.11, nginx 1.31.11, and httpx, katana, tlsx, naabu, schemathesis, checkov and retire in the tool pack. TypeScript stays on 6.0.3 and PostgreSQL on 18.
- The WSTG tool map names the tools Blindspot has: `o.zap`, `o.wapiti`, `b.websocket` and `b.oracle` replace ids that matched nothing. Apply the update on the Methodologies page to use them.

### Fixed

- A tool that writes to its own home or temporary folder (Nuclei, among others) works in the released image. The folder those are made in was closed to the account the tools run as, so such a tool failed with "Permission denied".
- The source code tools can read a pentest's imported code. In the released image they run as an account that was shut out of the folder, so every run ended with "Permission denied".
- The daily EPSS scores download again. EPSS answers the request for the current file with a redirect to the file of the day, which was reported as the failure "EPSS answered 302". Reading the downloaded file no longer stalls every other request for a few seconds.
- nmap, httpx and testssl.sh run. nmap was refused by the system because its file capabilities are not ones the container has; the app started a Python program that is also called `httpx` in place of ProjectDiscovery's; and testssl.sh was looked for at a path the image does not have, and needs more than busybox. In the tool pack, ysoserial finds Java and ffuf says its version.
- A mounted Docker socket can be used when its group is given with compose's `group_add`. The API dropped that group when it started, and said it was not allowed to use the socket. See [Docker](docs/how-to/docker.md#mounting-the-socket).
- The certificate the setup wizard gets from Let's Encrypt is installed. It was issued and then refused with "acme.sh could not be run: Permission denied", because the app could not reach the folder it saves it in.
- Every action in the audit log has words; several showed only their code.
- Agents are only offered tools that can run, and a test with none is marked blocked with the reason instead of spending model calls on it.
- A mission stops with a clear message when the AI provider cannot be reached or refuses its calls, instead of marking every test blocked. A finding that could not be verified is kept as unverified instead of losing the test.
- Two deployments started at once cannot both create a mission.
- httpx no longer looks for its own update while it tests a target.
- Pentests can run. The server had no agents or tool runner of its own, so deploying was refused and nothing happened.
- A playbook replaced on the Methodologies page is what the agents now work from; missions used the original.
- Checking the published WSTG checklist no longer reports an update only because the day changed.

### Security

- A newer Chainguard base image, for the glibc fixes (CVE-2026-136270 and CVE-2026-146838), and `golang.org/x/net` 0.64.0 in the Go tools of the tool pack (CVE-2026-97044).
- `pillow` CVE-2026-137940 (a crash in `ImageMath`, which neither the app nor `fpdf2` uses) has no fixed release yet, so the dependency audit ignores it until 2027-01-22.

## [0.0.4] - 2026-12-10

The fourth version: the Docker tool runner and tool pack, the built-in analyzers, and the Ollama SDK.

### Changed

- Ollama, local and cloud, now goes through the official `ollama` SDK, like Anthropic and OpenAI go through theirs: listing models and capabilities, and running agents and the chat (tool calls, thinking, streaming and token counts from `/api/chat`) instead of Ollama's OpenAI-compatible endpoint. The SDK never follows redirects and never sends a key the provider was not saved with.
- The checklist is now done in order. Categories run in the methodology's own order instead of being sorted by risk, and each category's tests run one at a time in their listed order instead of side by side, so what an early test (information gathering, for one) finds is there for the later ones. A test that waits for a person to approve a step holds back the ones after it. The "tests at the same time" cap is gone from the screens and ignored by the engine.
- Pausing a pentest now pauses its agents and marking it complete stops them (a running tool included); resuming it carries on only the missions its own pause stopped. Cancelling a mission stops a running tool at once instead of when it ends, and the steps that were running or waiting for approval are marked interrupted. The pentest page's Agents card has Pause, Resume and Stop buttons for an administrator.
- Building the image no longer prints Maven's "problem was encountered while building the effective model" warnings for ysoserial's old dependencies: they look for the JDK 8 file `lib/tools.jar`, so an empty one is put in the ysoserial build stage only.
- Every page now sits in the same padded, centred container: Agents, Agent Studio, Mission control and a pentest's Agents page had none, so their content touched the menu. A test fails if a page view is added without one, and Playwright checks the room around the content at six widths.
- Explained why `sqlite-libs` is in the container image although Blindspot only uses PostgreSQL: Wolfi's Python and `libldap` (through curl and the PostgreSQL client) depend on it, so it cannot be removed without removing them ([the container guide](docs/how-to/container.md#why-sqlite-libs-is-installed)).
- Dependencies brought up to date: Vue, Vue Router and the fonts on the frontend; FastAPI, uvicorn, SQLAlchemy, psycopg, cryptography 51, lxml, Pydantic AI, httpx2, Playwright, Ollama and more on the backend (and everything they pull in); schemathesis and Checkov in the tool pack. Vuetify stays on 4.3.x for now because 4.4's types do not accept an optional value under our strict TypeScript settings, and TypeScript stays on 6.
- The naabu build in the tool pack now uses `klauspost/compress` 1.20.2, which fixes CVE-2026-116591 (a denial of service through crafted zstd input) that Trivy started to report in 1.18.7.
- The image now uses Node.js 26 (`nodejs-26`, 26.15.0) for the web build and the tools that need Node (retire) instead of Node.js 24: Node.js 24.22.3 has four HIGH CVEs (CVE-2026-143941, -143942, -143943 and -143948) whose fix, 24.24.0, is not yet in Wolfi, while Wolfi's Node.js 26.15.0 already has it. The build, the lint and all 993 frontend tests pass on Node.js 26.

### Added

- Docker tool runner: with `BLINDSPOT_DOCKER_HOST` set to the Docker socket or a socket proxy, a tool can run in a container. Images come from a lock file by digest and are checked after each pull; every call to Docker and every container (not privileged, all capabilities dropped, non-root, read-only root file system, no host mounts or host network, memory, process and CPU limits) goes through an allow-list first; a run is killed on its time limit or output cap and its container is always removed. Pulls show their progress and a failure is said in words with what to do. See [Docker](docs/how-to/docker.md).
- A tool pack for the Docker tool runner, built right into the `blindspot` image: recon (subfinder, dnsx, httpx, katana, tlsx, naabu), web (ffuf, dalfox, testssl.sh, wafw00f, commix, SSTImap, retire, graphw00f, schemathesis), OSINT (theHarvester), ysoserial and Checkov, each pinned to an upstream version or tag, with no capability the tool runner does not already grant. The runner still starts a fresh, throwaway container per tool call; it's just one image, not five. See [Docker](docs/how-to/docker.md#the-tool-pack).
- Built-in analyzers, part 1: `b.http` (one page with the exchange kept as raw text), `b.dns` (records, SPF, DMARC, CAA, dangling CNAMEs and name servers, an optional zone transfer attempt), `b.tls` (versions, ciphers, certificate, Heartbleed, ROBOT and other flaws, HSTS, through `sslyze`), `b.params` (hidden parameters and paths, found by comparing answers) and `b.browser` (a real Chromium through Playwright that records DOM sinks, storage, live connections and requests). A scoped HTTP client checks the scope guard on every request and redirect and speaks HTTP/1.1 and HTTP/2. See [Tools](docs/how-to/tools.md#built-in-tools).
- Built-in analyzers, part 2: `b.saml`, `b.oidc` and `b.webauthn` (SAML responses, OpenID discovery documents and WebAuthn ceremony options, all read offline or with one GET); `b.session` and `b.csrf` (session fixation, cookie scope, missing anti-forgery tokens); `b.cache` (cache poisoning and cache deception); `b.race` (a parallel burst that finds a check-then-act race, not the narrowest single-packet ones); `b.inject` (a Host-header, CRLF, template-injection and query-error probe set) and `b.upload` (the EICAR test string under names a server should refuse); `b.graphql` and `b.grpc` (introspection and reflection); `b.websocket` (cross-origin WebSocket hijacking and event-stream CORS); `b.smuggle` (a CL.TE/TE.CL timing probe over a raw connection); `b.oracle` (a padding-oracle detector that never decrypts anything); `b.redos` (catastrophic backtracking, timed in a child process); `b.jsstatic` and `b.wasm` (JavaScript and WebAssembly read and parsed, never run); and `b.oast`, which sends a marker naming the pentester's own out-of-band listener and says where it went, since Blindspot runs no listener of its own. The scoped HTTP client gained `request` (any method, with a body) and `exchange` (raw bytes on a connection it opens itself, for a WebSocket handshake or a smuggling probe), each behind its own narrower protocol so a tool that only reads pages is never handed more than a `get`. See [Tools](docs/how-to/tools.md#built-in-tools).
- A tool that cannot run now says how to fix it: on the Tools page a missing program, an unreachable Docker or a missing image gets a "How to get it working" box with the steps in order and a Copy button on every command (install commands for Debian and Ubuntu, Alpine and Wolfi and macOS, `command -v` to find an existing copy, `docker pull` for the image, and a link to the tool's page or Docker's install guide). Blindspot only shows the commands; it does not run them.
- A live view of a pentest in progress: mission control has a Progress panel (how many tests are done, running, waiting for a person or failed, the findings so far, and what each working test is doing right now, in words), and the pentest's Agents card shows the same progress with a "Watch it live" button while a mission is going, refreshed every few seconds.

## [0.0.3] - 2026-11-30

The third version: the local tool runner, the agent techniques, mission control, the chat, the overview, CVE enrichment, white-box testing, Agent Studio and the setup wizard with Let's Encrypt.

### Changed

- SonarQube setup: two test files no longer contain a literal replacement character (Sonar warned about invalid UTF-8; they now write it as an escape), the test folders are named in `sonar-project.properties`, and the YAML and JSON analysers and two secret-detection rules Sonar offers behind feature flags are switched on.

### Added

- Agent Studio (Agents → Open Agent Studio): shows what each agent is programmed with (its prompt and version, tools with risk and approval, model, caps, memory, playbook and answer shape) and where each value comes from, and lets an administrator narrow a test agent's tools, caps, instructions, model, temperature and "ask a person at every step" for all test agents, a category, a test or one pentest. A setting can only narrow what the level above allows; one that names the scope, the permission policy, the kill switch or the risk limit is refused and logged. Every save is a version with a note, a diff in the audit log, a compare view and a rollback that is checked like a new setting, and a change applies to tests that start after it. A dry run shows the first request an agent would send on a pentest without calling a model.
- White-box testing with source code: an administrator imports the code of a white-box pentest as a zip or tar archive (unpacked safely: no path can leave the folder, links and the `.git` folder are left out, and size and file count are capped), sees what was imported, and removes it. Eight optional tools read it (Semgrep, Gitleaks, TruffleHog, OSV-Scanner, Trivy, Syft, Grype and Checkov), each with a parser that makes the one result shape; a finding now carries a code location, and the friendly view shows **View code**, the lines around it with secrets hidden. A stored result holds places and never code. Pieces of the code go to an AI provider only when an administrator turns that on for the pentest (off by default, switched off again when the code is replaced), and secrets are never sent. The WSTG tool map names these tools where they apply. The import dialog reads their output too.
- Two optional engines, Wapiti and OWASP ZAP, with a parser for each that makes the one result shape, and a licence and a note on what it means for how Blindspot gets the program, on every optional tool of the Tools page. Nikto is never bundled: a test checks that no Dockerfile or Nikto database is in the repository.
- Techniques of the test agents: an agent gives each fact a kind (login path, session, framework, role, endpoint, WAF or other) and another agent is shown the kind, the confidence and the test that learned it; a test's history is folded by size, not only by count, into a line that names each step; and, when an administrator turns it on, an agent may read a slice of an earlier step's result (never the raw output). The switches are on the Agents page and audited. A mission can be scored against five known vulnerable applications (OWASP Juice Shop, DVWA, WebGoat, OWASP crAPI and VAmPI) for precision, recall, false positives and cost per test.
- CVE enrichment: a finding can carry CVEs, and each shows its CVSS score, whether it is known to be exploited (CISA KEV) and how likely it is to be (EPSS), from NVD, CIRCL, OSV, CISA and FIRST. Every service is asked with a timeout, bounded retries that wait longer each time (and for as long as the service says), its own rate limit and a breaker that pauses a service that keeps failing. What is learned is kept in the database: a CVE for a day, and the KEV and EPSS lists downloaded daily with conditional requests. With the network off the kept answer is shown and marked as out of date, with how old it is. An administrator sets the CVEs of a finding, finds them by product and version (and package ecosystem), downloads the lists on demand and sets an optional NVD API key, which is sealed and only its last four characters are ever shown. A new CVE data page shows how fresh each list is and which services are paused.
- Mission control: a page for one mission (Agents → a mission → Mission control) that follows it live. It shows the plan, every tool call, what the mission has used of each cap, the steps waiting for a person (an administrator can approve or deny them) and the activity feed, and an administrator can pause, resume or cancel. The page follows the mission over one server-sent-events stream fed by a database trigger, says when it is live, reconnecting or paused, picks up from the last event after a drop, and does no work while its tab is hidden. The kill switch is on the page and now also stops the tools that are running, each with everything it started; the launcher gained a `kill_all` request for it.
- The AI usage page: tokens (in, out, thinking, cache read and write), speed and estimated cost of every model call, by day, provider, model, agent and pentest, with the cache hit rate, a cost-per-day chart that is also written out for a screen reader, and each provider's monthly budget with a warning from 80% and an alert when it is over. Administrators can download the calls as a CSV (cells a spreadsheet would run as a formula are made safe, and each export is in the audit log). A provider at its budget with the hard stop on stops the agents cleanly, and the mission says which budget ran out.
- The chat: a panel on every page, opened from the app bar, to ask about the open pentest (or all of them). Answers come from its findings, results and missions, stream in as they are written and cite the rows they rest on; a marker that points at a row that was not used is taken out. An administrator can be offered one action (pause, resume or cancel a mission, or run a finding's test again) that only happens when they press Confirm and goes through the same request, checks and audit entry as the button on the page; a viewer can only ask. What a model writes is only ever shown as text, the provider's budget applies and each answer is in the usage ledger.
- The overview: the page after sign-in now shows what matters across every pentest. Cards for open findings by severity, coverage of the methodology, missions running and recently ended, approvals waiting for a person, AI spend this month against each provider's budget, tools and providers that need attention, and the latest findings, all from one `GET /api/dashboard` request that refreshes every 10 seconds while the tab is visible. A new installation sees a welcome that leads to the first pentest.
- The local tool runner: a validated tool call now runs as an unprivileged process inside the container. The arguments are a list and never reach a shell; the program runs as the new `blindspot-tools` account through `setpriv`, with no capabilities, no-new-privileges, CPU, memory, process, file and open-file limits, a clean environment, a wall-clock timeout and an output cap that kill the whole process group, and its own work directory. A small root service, the launcher, does the starting for the API, which cannot change user itself. Every run gives a result record with the exact arguments, exit code or signal, duration, `timed_out`, `truncated` and the raw output, ready for the audit trail and the results store. The container job in CI checks the sandbox from inside the image.
- A `.env` file for the ports: when 443 or 80 is taken on a machine that runs several containers, set `BLINDSPOT_HTTPS_PORT` and `BLINDSPOT_HTTP_PORT` in a `.env` file next to `compose.yaml` (copy `.env.example`). `make up` now prints the address with the port from that file, and the compose lifecycle test in CI runs on ports chosen this way.
- The setup wizard: the first-run page is now four steps (setup code, your account, HTTPS, finish). It asks for a name, a username, an email address and a password, and can get a free Let's Encrypt certificate for your host name and install it. The certificate is proved through your DNS provider's API (IONOS, Cloudflare, Amazon Route 53, DigitalOcean, Hetzner, GoDaddy, Namecheap, OVH, Gandi, Porkbun, deSEC, Linode and Vultr) with acme.sh; the provider's keys go in the `.env` file next to `compose.yaml` (see `.env.example`) and are never typed into the page or shown. A test run against Let's Encrypt's staging service, with a progress bar, checks the keys before anything is created, and the real certificate is requested when you finish. A certificate watcher in the container moves a new or renewed certificate to nginx and reloads it, and the certificate is renewed when 30 days are left. After the first administrator exists every setup route answers `404`. Accounts now have an email address (shown to administrators, editable) and administrators can request and follow certificates through `/api/certificates`.

## [0.0.2] - 2026-11-29

The second version: the security tools and the agents. It adds the tool manifests and registry, the scope guard and permission policy, the core tool pack, the results pages, the agent runtime, the Agents page, findings and the Tools page, and `make up`, `make down` and `make delete`. The tool runner that executes a mission's steps comes in the next version, so missions still answer `no_runner`.

### Changed

- The image now runs Python 3.14.10, nginx 1.31.10 and PostgreSQL 18.7, the latest patch releases. The build fails if a lower version would be installed, the smoke test checks the running container, and CI uses the same Python and PostgreSQL.
- Fix the Agents page's SonarQube findings and add browser coverage for following a mission.

### Added

- Tool manifests and the tool registry: a validated description of each tool (risk class, capabilities, typed parameters, timeouts, output cap, plain-language explanation), a command-line builder that fills one argument for each value and never makes a shell string, bundled manifests as YAML, and administrators' custom tools (ids start with `x.`) with a read, preview and edit API.
- The tool scope guard and the permission policy: every target of a tool call is looked up and checked address by address against the pentest's scope (loopback, metadata and other never-reachable addresses are always refused, ranges and whole-host scans need the whole host or range in scope), and a rule table decides per agent role, tool and pentest whether a call runs on its own, asks a person or is denied. Intrusive tools always ask, destructive tools are off, and a kill switch and a paused pentest stop everything. Administrators manage the rules and the kill switch through the API, and every decision has a plain-words reason.
- The core tool pack: manifests for Nmap, sqlmap, Nuclei, ffuf, testssl.sh, wafw00f, httpx, WhatWeb and Nikto, and five built-in tools (headers, cookies, CORS and CSP; a JWT inspector; robots, sitemap and security.txt; a form and parameter spider; a session token strength check). One result shape for every tool, with hardened parsers for each tool's output (no XML entity is expanded, nesting, size and list length are capped), tested on real captured output, and a plain-words summary of any result. The image now includes nmap, sqlmap, `dig` and `whois`; the bigger tools are installed by the runner.
- Results: every pentest keeps the results of tool runs, imported tool output and notes written by hand. Each result can be read in plain words (with a port map, a TLS grade and a header scorecard), as sortable tables, or as the raw output with the command, search, copy and download, and the view each person picks is remembered. Credentials a tool finds are sealed and masked, and showing one is audited. Results can be searched and filtered, tagged, deleted to the trash and restored, singly or in bulk. Explaining a result with an agent comes with a later ticket.
- The agent runtime: a mission plans the pentest's tests in code (observing categories first, then active, then intrusive; tests that need what the target does not show, that a person already settled, that are above the pentest's risk limit or that are for a person are skipped with the reason) and runs them with category agents and model-driven test agents. Every tool request goes through the manifest checks, the scope guard and the permission policy whatever the model says, a step runs once and is never repeated after a restart, step, token, cost and time caps and the kill switch are read from the database before every step, a step that needs approval waits for an administrator and is checked again when approved, and a finding is replayed by a verifier before it counts. A model can raise a test's verdict but never lower one. Missions are started, paused, resumed, cancelled and followed through the missions API with an event log. The tool runner that executes steps is a separate ticket, so missions answer `no_runner` until one is connected.
- The Agents page and agent settings: the commander, a category agent per category and a test agent per test with their runs, success rate, cost and last run (tree or grid, search, filter by risk); the default caps of a mission and three presets (passive recon only, safe full assessment, deep dive); immutable prompt versions for the test agent and the verifier with a line diff, choosing a version and putting the built-in one back, recorded on each mission; and a deploy flow on a pentest that previews what a mission would run and spend, asks for a confirmation of the scope (which the server requires) and then follows the mission with approvals, pause, resume and cancel. Changes to caps and prompts are audited. Settings that differ per category or test and custom agents come later.
- Findings: a finding is a rated, evidenced problem of a pentest. Findings are written by hand, made from the issues of a result, imported (a Blindspot export or SARIF) or reported by agents, each with a number per pentest, CWE and OWASP Top 10 (2021) classes, and a CVSS 4.0 and 3.1 rating whose scores the server works out from the vector (a calculator is in the form). Statuses move along allowed lines with a note, a person or an agent's replay can verify a finding, and a retest can be asked for. Evidence (notes, requests and responses, screenshots up to 2 MB, links to results) is sealed in the vault, masked everywhere and revealed only by an administrator, with the reveal audited. Findings that look alike are flagged and can be merged, every change is on a timeline with comments, and findings can be searched, filtered, grouped, sorted, deleted to the trash and changed in bulk, and exported as JSON, CSV or SARIF. The pentest page, the result page and the Agents page link to them.
- The Tools page and tool settings: every tool with its risk class, where it runs and what is wrong if it cannot; a default of Auto, Prefer Local, Prefer Docker or Docker only; and, per tool, Local or Docker, a program path or an image with its digest, a timeout, an output cap, a rate limit per target, CPUs and memory, a lower risk ceiling and an off switch. A tool set to one way is never moved to the other: it is stopped and told why, and only the Prefer defaults fall back. A tool that is switched off or held below its risk class is refused before it runs. The Test button runs the tool's version check without a shell and shows the command, exit code, time and output. Changes are audited. Running tools in Docker and pulling images come with the runner.
- `make up` builds the image and starts Blindspot, `make down` stops it and keeps all data, and `make delete` removes everything including the volumes and the build cache after asking for confirmation. CI tests that the data survives `make down` and `make up`.

## [0.0.1] - 2026-11-25

The first version: the foundation of the platform. It has the container, sign-in and the secrets vault, the AI provider settings, the methodology engine with the OWASP WSTG checklist, and pentests with their authorization gate, scope and checklist. The agents and the security tools come in the next versions, so this version cannot run a test yet.

### Added

- **Single container** with nginx and TLS (a self-signed certificate on the first start), the API and PostgreSQL 18 on a unix socket with no password, supervised by s6. The image is built from a digest-pinned Wolfi base, runs read-only with its capabilities dropped, and shuts down cleanly. The database is migrated when the container starts, after a `pg_dump` copy when the structure will change.
- **Continuous integration**: formatting, actionlint, ShellCheck and hadolint (from images pinned by digest), ruff, pyright, bandit, ESLint and vue-tsc, pytest and Vitest with coverage, Playwright against the API and against the real image (three shards each, with merged browser coverage), Trivy for dependencies, secrets and the image, CodeQL, zizmor, SonarQube with a quality gate and a report of what it found, and a ticket-key check on every branch, commit and pull request title. Dependabot raises weekly updates.
- **Release workflow** that builds, scans and smoke tests the image for amd64 and arm64, publishes a multi-platform image to the GitHub Container Registry with signed build provenance and SBOMs, and attaches the SBOMs to the release.
- **Backend** on FastAPI with SQLAlchemy 2 (async), psycopg 3 and Alembic, with structured logs that redact secrets, one error shape for every failure, and a health route that reports the release.
- **Secrets vault**: AES-256-GCM sealing with a key per purpose derived by HKDF-SHA256, sealed column types, an app secret key that can be rotated, and log redaction.
- **Accounts**: first-run setup with a setup code, Argon2id passwords (the hash is sealed too), sessions, administrator and viewer roles, sign-in lockout, CSRF checks, passkey (WebAuthn) sign-in with user verification and clone detection, and an audit log.
- **Web app** on Vue 3, Vuetify and TypeScript: the Situation Room design in a dark and a light theme, a collapsible menu built from the router, a command palette, a switch for visual effects, shared loading, empty and error states, and a layout that works on a phone. Dialogs have accessible names, and axe checks every page in both themes.
- **Pages** for first-run setup, sign-in, passkeys and the account, for users and the audit log (administrators), and for the terms of use.
- **Terms of use** that everyone accepts before using the app, versioned by a fingerprint of the words, with `DISCLAIMER.md`, `ACCEPTABLE_USE.md` and `SECURITY.md`.
- **AI providers**: Anthropic, OpenAI and Ollama (local and cloud) behind one interface on Pydantic AI, keys sealed in the vault, an address guard that refuses private and metadata addresses for hosted providers, test connection, fetch models, a price catalog with overrides, a usage ledger with token classes and cost, monthly budgets with a hard stop, a default model for each agent role, and a settings page for all of it.
- **Methodology engine**: methodologies as data (YAML packs), the OWASP WSTG checklist (13 categories, 133 tests) imported and mapped to tools, playbooks for each test, and a Methodologies page.
- **Pentests**: create, edit, clone, archive, trash, restore, export and import; a scope compiler that refuses ranges and addresses it must never allow; an authorization gate and status lifecycle (permission statement kept with who agreed, when and from where); a per-pentest checklist with status, notes, evidence links and custom tests; authorization warnings in the forms and a launch dialog that lists what will run.
- **Documentation**: the platform plan, research notes, a guide for each part, the logo, and the Apache License 2.0.

[Unreleased]: https://github.com/brianbaggs35/blindspot/compare/0.0.9...HEAD
[0.0.9]: https://github.com/brianbaggs35/blindspot/compare/0.0.8...0.0.9
[0.0.8]: https://github.com/brianbaggs35/blindspot/compare/0.0.7...0.0.8
[0.0.7]: https://github.com/brianbaggs35/blindspot/compare/0.0.6...0.0.7
[0.0.6]: https://github.com/brianbaggs35/blindspot/compare/0.0.5...0.0.6
[0.0.5]: https://github.com/brianbaggs35/blindspot/compare/0.0.4...0.0.5
[0.0.4]: https://github.com/brianbaggs35/blindspot/compare/0.0.3...0.0.4
[0.0.3]: https://github.com/brianbaggs35/blindspot/compare/0.0.2...0.0.3
[0.0.2]: https://github.com/brianbaggs35/blindspot/compare/0.0.1...0.0.2
[0.0.1]: https://github.com/brianbaggs35/blindspot/releases/tag/0.0.1
