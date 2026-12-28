# Tools

An agent never runs a command. It asks for a **tool** with some values; the app checks the values against the tool's **manifest** and builds the argument list. This page covers the manifest, how values become a command line, the registry, where each tool runs and the limits it runs under (the Tools page), the scope guard, permissions and the API. The runner that executes a call is described under [The local runner](#the-local-runner).

## The manifest

A manifest is data, checked when it is loaded. Bundled manifests are YAML files in `backend/app/tools/bundled`; an administrator's own are stored in the database. A mistake is refused with the field and the reason, never ignored: unknown fields are errors.

```yaml
id: c.nmap # tier letter, a dot, a name: the ids methodologies use
name: Nmap
tier: core # builtin | core | pack | optional | custom
binary: nmap # a name, looked up in the system folders and then PATH, or an absolute path
risk: active # passive | active | intrusive | destructive
capabilities: [NET_RAW] # the only ones a tool may ask for: NET_RAW, NET_ADMIN, NET_BIND_SERVICE
params:
  targets: { type: target, required: true, many: true }
  ports: { type: ports, default: top-1000 }
  scan: { type: enum, values: [connect, syn, version], default: connect }
  rate: { type: integer, minimum: 1, maximum: 1000 }
argv: # arguments after the binary
  - -oX
  - "-"
  - { when: scan, equals: syn, args: ["-sS"] }
  - { when: rate, args: ["--max-rate={rate}"] }
  - -p
  - "{ports}"
  - "{targets...}"
version: { args: ["--version"], pattern: "Nmap version ([0-9.]+)" }
timeout_s: 900
max_output_mb: 20
parsers: [nmap_xml]
explain: Looks for open network doors (ports) on a server and what listens behind them.
could_go_wrong: Active scanning can trigger alerts and, rarely, upset fragile devices.
```

`explain` and `could_go_wrong` are plain-language text for the Tools page. `category` puts the tool in one of the page's groups: `information`, `configuration`, `identity`, `authentication`, `authorization`, `session`, `injection`, `errors`, `cryptography`, `logic`, `client`, `api`, `wasm`, `scanners`, `code` or `other` (`other` when left out). `memory_mb` is the memory limit a run gets when an administrator sets none. `env` sets up to eight variables for a Local run, where `{cache}` in a value becomes a folder that is kept from run to run; a custom tool may set none. `image_program` is the program's name inside `image` when it differs from `binary`. A tool written in Python inside the app has `execution: builtin` and a `handler` instead of a binary and arguments. `Manifest.model_json_schema()` is the JSON Schema.

### Parameter types

| Type      | A value is                                                                                          |
| --------- | --------------------------------------------------------------------------------------------------- |
| `string`  | Text up to `max_length` (200 by default), optionally matching `pattern` completely                  |
| `integer` | A whole number within `minimum` and `maximum`                                                       |
| `boolean` | `true` or `false`; only used in a `when`, never as text                                             |
| `enum`    | One of `values`                                                                                     |
| `ports`   | `80,443,8000-8100` or `top-1000`, every port from 1 to 65535                                        |
| `target`  | A web address, host name, address or address range. Never starts with a dash and holds no spaces    |
| `file`    | A relative path with no `..`, `.` or empty parts, resolved by the runner under the app's data files |

`many: true` makes a list (string, enum, target or file) with at most `max_items` entries. A parameter is `required`, has a `default`, or is optional and then only used inside its own `when`. Every value must have no control characters: no NUL and no new line.

## How a command line is built

The templates in `argv` are the only source of arguments:

- `{name}` is replaced by the value, inside **one** argument. A value is never split on spaces and never joined into a string for a shell.
- `{name...}` as a whole argument gives one argument for each value of a list.
- `{{` and `}}` are literal braces. Any other brace is a mistake and the manifest does not load.
- `{ when: name, equals: x, args: [...] }` adds arguments only when the parameter is set (and is `x`, when `equals` is given).
- A value at the start of an argument may not begin with a dash, so it cannot pose as an option (`--script=...`). A value after a literal such as `--rate=` can hold anything its type allows.
- The whole line is limited to 2,000 arguments, 128 KiB and 8 KiB per argument.

Checked when the manifest loads: every placeholder names a parameter that will have a value, every parameter is used, a boolean is only used in a `when`, a list is only spread, and the version check uses no parameters. A shell, or a program that starts other programs (`sh`, `bash`, `env`, `xargs`, `sudo`, `nsenter`, `find` and the like), can never be a tool's binary.

`build_call(manifest, values)` returns the argument list (starting with the binary), the checked values and `targets`, every value of every `target` parameter, which the scope guard checks before anything runs. Unknown values and missing required ones are errors, not ignored.

## Custom tools

A tool Blindspot does not ship with can be added by an administrator. Choose **Custom tools** on the Tools page, then **Add a tool**. The same form edits a tool, and each tool has a page that shows its definition, how it runs, and the exact command a set of values would make.

The form asks for:

- **What it is:** a name, an id, the category it is for (the WSTG categories, or a group for tools that fit none), the most it can do (passive, active, intrusive or destructive), what it does and what could go wrong. The id starts with `x.`, cannot change later and can never replace a bundled tool.
- **Where it runs:** a Docker image, or a program installed in the Blindspot container (below).
- **Values it takes:** each with a kind (target, text, whole number, yes or no, one of a list, ports, file, place in the source code). A target is checked against the pentest's scope before anything runs.
- **Command:** the arguments in order, one to a row. `{name}` is a value and `{name...}` a list. An argument can be added only when a value is set, or equals something. A value is never split, joined into a string for a shell, or read as an option.
- **Checks and limits:** the version check the **Test** button runs, time, output and memory limits, which exit codes mean it worked, and which output reader turns what it prints into findings (none keeps the raw text).

Agents use a tool only when a test names it: add it to a test's playbook in **Methodologies**.

### A tool in a Docker image

Name the image the way you would pull it, such as `projectdiscovery/nuclei:latest` or `ghcr.io/owner/tool:1.2`, and press **Find image**. Blindspot asks Docker for it (what is on the machine first, then the registry, without downloading anything) and saves the name pinned to its digest, `registry/repository@sha256:...`, so a moving tag changes nothing. An image that is only on the machine that runs Docker (you built it there and never pushed it) is saved by its id. When the image is not there yet, saving starts the download, and the tool's page shows how far it has got.

The program you name is started as the container's entry point, so it replaces the image's own. The container is the same locked-down one every tool gets (see [Docker](docker.md#what-a-tools-container-may-be)): unprivileged, read-only, no host folders, only the bridge network. **Connect Docker first**; without it only a name that already has a digest can be saved. A socket proxy also has to allow looking up a registry digest (`DISTRIBUTION=1` in Tecnativa's).

### A program installed in the Blindspot container

Blindspot runs in a container, so the path you give is inside it, not on the machine that runs Docker. Mount the folder that holds the program, read-only, and give the full path:

```yaml
services:
  blindspot:
    volumes:
      - ./tools:/opt/custom-tools:ro
```

Then use `/opt/custom-tools/mytool` as the path. A path has to be under `/usr`, `/bin`, `/sbin` or `/opt`: a program anywhere else, such as in the data folder that holds what people upload, is never looked at or run. The program has to run on Linux inside the image (Wolfi, glibc; a static binary is safest) and be readable and executable by everyone (`chmod 755`), because tools run as an unprivileged user. If it is not found, the tool's page says so and shows these steps.

### Rules that apply to every custom tool

- It runs a program that is not a shell or an interpreter (`python`, `perl`, `node`, `awk`, `sed` and the like are refused, because `-c` or `-e` would turn every value into code).
- It asks for no capabilities and sets no environment variables.
- It goes through exactly the same checks as a bundled manifest, and the same scope guard, permissions and audit as every other tool.
- Its definition says where it runs, so the default for all tools does not move it: an image runs in Docker and a path runs here. Only **Docker only** overrules this, keeping every tool out of the Blindspot container. A tool's own **Settings** can still choose.

At most 100 custom tools can exist. Creating, changing and removing one is in the audit trail (`tool.custom.create`, `tool.custom.update`, `tool.custom.delete`), with the risk class and program but never any value.

## The registry

`load_registry` merges the bundled manifests with the stored custom ones on every request, so a change shows up without a restart. Each tool carries its `origin` and a `fingerprint` (a short hash of the manifest) so a run can record exactly which definition it used. A stored manifest that no longer validates (the rules became stricter) is skipped and logged, not allowed to break the list.

## The core tool pack

Forty-seven tools ship with the app as YAML manifests in `backend/app/tools/bundled`. The letter of the id says which group a tool was first planned in (`c` core, `p` pack, `o` optional, `b` built in). Methodologies name tools by id, so an id keeps its letter when a tool moves: the source-code tools are in the image now and keep their `o.`.

| Id             | Tool                          | Risk      | Output parser      | In the image |
| -------------- | ----------------------------- | --------- | ------------------ | ------------ |
| `c.nmap`       | Nmap, ports and services      | active    | `nmap_xml`         | yes          |
| `c.sqlmap`     | sqlmap, SQL injection         | intrusive | none (raw text)    | yes          |
| `c.nuclei`     | Nuclei, template checks       | active    | `nuclei_jsonl`     | yes          |
| `p.ffuf`       | ffuf, hidden paths            | active    | `ffuf_json`        | yes          |
| `p.testssl`    | testssl.sh, TLS               | active    | `testssl_json`     | yes          |
| `p.waf`        | wafw00f, firewall detection   | active    | `wafw00f_json`     | yes          |
| `p.pd`         | httpx, one plain request      | passive   | `httpx_jsonl`      | yes          |
| `o.whatweb`    | WhatWeb, software recognition | active    | `whatweb_json`     | yes          |
| `o.nikto`      | Nikto, old web scanner        | active    | `nikto_csv`        | no           |
| `o.wapiti`     | Wapiti, injection scanner     | active    | `wapiti_json`      | yes          |
| `o.zap`        | OWASP ZAP, full web scanner   | intrusive | `zap_json`         | no           |
| `o.semgrep`    | Semgrep, code patterns        | passive   | `semgrep_json`     | yes          |
| `o.gitleaks`   | Gitleaks, secrets in code     | passive   | `gitleaks_json`    | yes          |
| `o.trufflehog` | TruffleHog, secrets in code   | passive   | `trufflehog_jsonl` | yes          |
| `o.osv`        | OSV-Scanner, dependencies     | passive   | `osv_json`         | yes          |
| `o.trivy`      | Trivy, dependencies and IaC   | passive   | `trivy_json`       | yes          |
| `o.syft`       | Syft, software inventory      | passive   | `syft_json`        | yes          |
| `o.grype`      | Grype, known vulnerabilities  | passive   | `grype_json`       | yes          |
| `o.checkov`    | Checkov, infrastructure code  | passive   | `checkov_json`     | yes          |
| `b.headers`    | Headers, cookies, CORS, CSP   | passive   | built in           | built in     |
| `b.jwt`        | Token inspector               | passive   | built in           | built in     |
| `b.wellknown`  | robots, sitemap, security.txt | passive   | built in           | built in     |
| `b.spider`     | Forms and parameters          | active    | built in           | built in     |
| `b.entropy`    | Session token strength        | active    | built in           | built in     |
| `b.http`       | One request, raw capture      | passive   | built in           | built in     |
| `b.dns`        | DNS and takeover checks       | active    | built in           | built in     |
| `b.tls`        | TLS audit                     | active    | built in           | built in     |
| `b.params`     | Hidden parameters and paths   | active    | built in           | built in     |
| `b.browser`    | Instrumented browser          | active    | built in           | built in     |
| `b.saml`       | SAML response checker         | passive   | built in           | built in     |
| `b.oidc`       | OpenID provider checker       | passive   | built in           | built in     |
| `b.webauthn`   | Passkey options checker       | passive   | built in           | built in     |
| `b.session`    | Session cookie and fixation   | active    | built in           | built in     |
| `b.csrf`       | Cross-site request forgery    | passive   | built in           | built in     |
| `b.cache`      | Cache poisoning and deception | active    | built in           | built in     |
| `b.race`       | Race condition probe          | intrusive | built in           | built in     |
| `b.inject`     | Injection probe set           | active    | built in           | built in     |
| `b.upload`     | File upload checker           | intrusive | built in           | built in     |
| `b.graphql`    | GraphQL checker               | active    | built in           | built in     |
| `b.grpc`       | gRPC reflection check         | active    | built in           | built in     |
| `b.websocket`  | WebSocket/stream origin check | active    | built in           | built in     |
| `b.smuggle`    | Request smuggling timing      | intrusive | built in           | built in     |
| `b.oracle`     | Padding oracle detector       | active    | built in           | built in     |
| `b.redos`      | ReDoS check                   | passive   | built in           | built in     |
| `b.jsstatic`   | JavaScript static check       | passive   | built in           | built in     |
| `b.wasm`       | WebAssembly module check      | passive   | built in           | built in     |
| `b.oast`       | Out-of-band callback probe    | active    | built in           | built in     |

Every tool marked "yes" is in Blindspot's image and runs Local with nothing to install. Nuclei's templates are in the image too, at a pinned release, so it needs no download before its first run. Nothing here is destructive: sqlmap runs at risk level 1 with no stacked queries, Nuclei always leaves out its denial-of-service, fuzzing and brute-force templates, and Nikto is told to skip its denial-of-service group.

### Engines and their licences

Two tools are not in the image: OWASP ZAP and Nikto. Each publishes an official image, which an administrator downloads with **Download image** on the Tools page and which then runs in Docker ([Images from a tool's maker](docker.md#images-from-a-tools-maker)). The Tools page shows each tool's licence and what it means for how Blindspot gets it. A tool runs as its own process, so its licence does not reach Blindspot.

- **Wapiti** (GPL-2.0, in the image) crawls a site and tries cross-site scripting, SQL injection, redirects, CRLF injection and header checks. It is asked for a fixed list of modules; the ones that run commands, upload files, store scripts or guess passwords (`exec`, `file`, `upload`, `permanentxss`, `brute_login_form`, `timesql`) are left out, which is why it is `active`. Its parser reads the JSON report from among the banner and summary it prints. The fixture is real output (Wapiti 3.3.5 against a small local server). Its software recognition downloads its list of signatures from the internet on each run, and finds nothing without it. Its headless browser is not included.
- **OWASP ZAP** (Apache-2.0) runs its quick scan from the command line, with the crawler and the active scanner, so it is `intrusive`. It is large (the image is about 1.1 GB) and needs Java, which its image has. Its parsers read the XML and `traditional-json` reports. The fixtures are written from ZAP's documented report formats, and the arguments are the documented quick-scan options: neither has been checked against a running ZAP yet.
- **Nikto** (the program is GPL-2.0) is never bundled. Its vulnerability databases may only come with the official package or image, so Blindspot never contains them (a test checks that no Dockerfile or database file of Nikto is in the repository). Download its official image from the Tools page, or install the official package.
- **WhatWeb** (GPL-2.0 or later, in the image) identifies the software of a site.

Not yet: SearXNG.

### Source-code tools (white box)

Eight tools in the image read the code of a white-box pentest instead of attacking a target: Semgrep (patterns of insecure code; GNU LGPL-2.1, its rules are under the Semgrep Rules License), Gitleaks (MIT) and TruffleHog (AGPL-3.0) for secrets, OSV-Scanner, Trivy and Grype (Apache-2.0) for known vulnerabilities in dependencies, Syft (Apache-2.0) for the inventory of software, and Checkov (Apache-2.0) for Terraform, Kubernetes, Docker and similar files. All are `passive`: they only read files, so they need no scope, and they run only on a white-box pentest that has had its code imported (see [Source code](source-code.md)). Each runs as its own process, so none of these licences reaches Blindspot. TruffleHog is built from its published source at the version the Dockerfile names (`TRUFFLEHOG_VERSION`), which is where to get the source the AGPL offers.

- A parameter of the new type `source` takes a path inside the imported code (default: the whole of it). It is checked as a relative path with no `..`, then joined to the folder Blindspot unpacked the code into, so a call can never read outside the code.
- Every tool is started with the switches that keep it quiet and offline where it can be: Gitleaks `--redact`, TruffleHog `--no-verification --no-update` (it never tries a key it finds), Semgrep `--metrics=off --disable-version-check`, OSV-Scanner `--no-resolve`, Trivy `--disable-telemetry`, Checkov `--soft-fail --skip-download`. A manifest can list the exit codes that mean "ran, found something" (`ok_exit_codes`), as OSV-Scanner exits with 1 when it finds a vulnerability.
- What a result stores is a **place** (`path`, `line`, `end_line`), never the code: the parsers leave out the matched code and a found secret. A person reads the lines around a place from the imported code, with secrets hidden, with **View code** on a result (see [Source code](source-code.md)).
- What leaves the machine when these run: Semgrep fetches its rule sets, Trivy and Grype fetch their vulnerability databases, and OSV-Scanner sends package names and versions (never code) to OSV. Without internet access Semgrep, Trivy, Grype and OSV-Scanner cannot do their whole job.
- Trivy and Grype download their databases on their first run, several GB in all, and keep them in `/data/tool-cache`, so allow for that on the data volume. The first run of each takes longer than later ones. Deleting the folder frees the space, and the next run downloads again.
- These tools reserve a lot of memory to start, so their manifests raise the limit: 4 GB for Nuclei, 8 GB for Semgrep, Trivy, Grype and TruffleHog. It is a limit on address space, not memory they are sure to use. Semgrep also runs two jobs at once rather than one per processor, because each job reserves more of it.
- The fixtures for Semgrep, Gitleaks, Checkov, Trivy (secrets and misconfiguration), Syft and OSV-Scanner are real output; those for Grype, TruffleHog and Trivy's vulnerabilities are written by hand from the documented formats because their databases could not be downloaded here (see `backend/tests/fixtures/tools/README.md`). CI runs all eight on a small sample in the built image (`.github/scripts/source-check.py`).

### One result shape

Every tool, parsed or built in, ends as a `ToolResult` (`app/tools/parsers/schema.py`): hosts with services, web responses, technologies, TLS findings, issues (a title, a severity, how sure the check is, a target, evidence, a code location for tools that read code, and a reference such as a template id), credentials, artifacts, a list of warnings and a `truncated` flag. Agents, the results pages and the findings code read only this, never a tool's own format. `summarize(result)` makes the plain-words lines shown first on a results page.

A parser is a function from bytes to a `ToolResult` and is listed in `PARSERS`. The rules every parser follows:

- Output is data, never trusted: it may be malformed, hostile or enormous. A parser raises only `ParseError`, with a message that is safe to show, and the raw output is kept for a person to read.
- XML is read with a hardened parser (no entity is expanded, no DTD is loaded, nothing is fetched); a document that declares an entity is refused. JSON that is nested more than 40 levels is refused. Output over 64 MiB is refused.
- Every list stops at 5,000 items and the result says it was cut short. A line or an entry that cannot be read is left out and counted in a warning, not a crash.
- Bytes that are not UTF-8 are replaced.
- A secret a tool finds is a `SecretStr`, so it is never printed or dumped to JSON by accident.

Real captured output for each tool is in `backend/tests/fixtures/tools` (see its README for how each file was made), with the result each parser makes of it in `golden/`. After changing a parser on purpose, run `BLINDSPOT_UPDATE_GOLDEN=1 uv run pytest tests/test_tools_parsers.py` and read the diff. The Nuclei and httpx fixtures are written from the documented formats and will be replaced with captured output once the Docker runner can run those tools.

### Built-in tools

A built-in tool is Python inside the app (`app/tools/analyzers`). It never opens a connection: it is given a `Fetcher`, which the runner builds so that every request, and every redirect it follows, is checked with the scope guard first. A test gives it canned pages instead.

- **`b.headers`** reads one page twice (the second time with a made-up `Origin`) and reports missing or weak HSTS, `X-Content-Type-Options`, framing protection, `Referrer-Policy` and `Permissions-Policy`, version leaks in `Server` and `X-Powered-By`, cookie flags (`Secure`, `HttpOnly`, `SameSite`, the `__Host-` rules; values are never printed), CORS (any origin, the `null` origin, an origin that is repeated back, with or without credentials) and a Content-Security-Policy evaluation (no script limit, inline script and eval without a nonce or hash, wildcards, shared script hosts, no `object-src`, `base-uri` or `frame-ancestors`, report-only policies).
- **`b.jwt`** decodes a token and never verifies it or puts it in the result: no signature or `alg: none`, shared-secret signing, a header that names its own key (`jku`, `x5u`, `jwk`, `x5c`), a `kid` that looks like a path or a query, no expiry, an expiry more than a year away, and claims that look sensitive.
- **`b.wellknown`** reads `robots.txt` (paths, sensitive-looking paths, sitemaps), the sitemap (same site only, at most three) and `security.txt` (a contact, an expiry that has not passed).
- **`b.spider`** reads up to 20 pages of one site and lists forms and parameters. It flags a password sent without HTTPS, a form on an HTTPS page that posts to HTTP, forms that change data without an anti-forgery token and file uploads. It never submits a form and never runs script.
- **`b.entropy`** asks for a page several times with no cookie and checks the session ids it hands out: repeats, counters, a shared start and an estimate of the guessing work (at least 64 bits, 112 comfortable). It reports lengths and bit counts, never the ids.

- **`b.http`** asks for one page and reports its status, size, title and server, with the request and the answer as raw text (the values of `Authorization`, `Cookie` and `Set-Cookie` are replaced with `[hidden]`).
- **`b.dns`** reads a domain's records and reports a missing or loose SPF, DMARC that only monitors, a missing CAA, and dangling CNAMEs and name servers (the target no longer exists, on a service where anyone can claim the name, which is a subdomain takeover). With `zone_transfer` on it also asks each name server for the whole zone; what comes back is not kept.
- **`b.tls`** scans a server with `sslyze` (a host and port, 443 if left out): old protocol versions, weak cipher suites, the certificate (expiry, trust, name, key size, signature), Heartbleed, CCS injection, ROBOT, compression, renegotiation, fallback SCSV and HSTS. The scan opens a few hundred connections, so the whole host must be in scope.
- **`b.params`** finds parameters a page reads without showing them, by asking with batches of names and halving the batches that change the answer (the page's own noise is measured first), or finds common files and folders the site does not link, comparing with what a made-up path returns so a site that answers everything does not look full. It stops at `max_requests` and says so.
- **`b.browser`** opens the page in Chromium (through Playwright) and records where script turns text into code or markup (`innerHTML`, `document.write`, `eval`, `new Function`, a string given to a timer), whether text from the address reaches one (likely DOM XSS), credentials kept in web storage, WebSocket and EventSource connections, `message` listeners, service workers, mixed content and every other site the page loads from. Every request the browser makes is asked of the scope guard first, so the page cannot reach what the pentest does not allow. `BLINDSPOT_BROWSER_PATH` names the Chromium to run (empty: Playwright's own); with none installed the tool says so instead of failing.
- **`b.saml`**, **`b.oidc`** and **`b.webauthn`** read what is pasted or fetched, never a live sign-in: `b.saml` reads a pasted SAML response (XML or the base64 a browser posts) for no signature, the response signed but not the assertion (open to signature wrapping), several assertions, weak signature or digest methods, no expiry or audience, and XML comments that can split a `NameID`. `b.oidc` reads an OpenID provider's discovery document for the implicit flow, no PKCE, `alg: none` or shared-secret tokens, plain-HTTP endpoints and `request_uri`. `b.webauthn` reads the options a server sends for a passkey ceremony for a missing or short challenge, no relying party id, user verification not required, direct attestation and credential lists that let an attacker learn whether a username exists.
- **`b.session`** reads the session cookies a page sets (shared with every subdomain, kept for weeks, an id carried in an address) and sends a session id it made up to see whether the server adopts it, which is session fixation.
- **`b.csrf`** reads a page's forms and flags one that changes data with no anti-forgery token while its session cookies have no `SameSite` protection, a short token, or a password sent with GET.
- **`b.cache`** sends headers a cache is known to ignore (`X-Forwarded-Host` and similar) with a unique query on every probe and checks whether the page changes and is stored (cache poisoning), and whether a made-up static-looking path under the page returns it and may be cached (cache deception).
- **`b.race`** sends the same request several times at once and counts how many the server accepted; more than the action allows (a coupon used once) means it checks and acts without a lock. It really performs the action, so it is `intrusive`.
- **`b.inject`** tries a handful of harmless markers in one parameter: a different `X-Forwarded-Host` (reset links built from it), a line break (header injection), template syntax such as `{{1337*7}}` (server-side template injection, several engines) and quote characters (XPath and LDAP errors), and reports only what the server visibly acted on.
- **`b.upload`** uploads the EICAR antivirus test string under names and types a careful server should refuse (`.php`, `.jsp`, `.aspx`, a double extension, `.html`, `.svg`, a path in the name) and reports the ones it takes. It stores files on the target and does not delete them, so it is `intrusive`.
- **`b.graphql`** asks a GraphQL endpoint whether introspection is on, whether a misspelt field gets a "did you mean" suggestion, and whether it accepts batched queries, many aliases of one field, and queries in the address.
- **`b.grpc`** asks a gRPC server (HTTP/2) to list its services with the reflection protocol, which is the whole map of the service if it answers.
- **`b.websocket`** tries to open a WebSocket from the target's own origin, from a made-up other origin, and with no `Origin` header at all; one that opens for the other origin is cross-site WebSocket hijacking. For an event stream (`kind: stream`) it reads the CORS policy on the answer instead.
- **`b.smuggle`** sends requests with conflicting `Content-Length` and `Transfer-Encoding` headers on raw connections and times whether the server hangs waiting for bytes that never come, which is how a front end and a back end that disagree where a request ends (CL.TE, TE.CL) are found. It only reports a suspicion from timing, because it cannot otherwise prove the gap.
- **`b.oracle`** changes one byte of an encrypted value the server issued, first in its data and then in its padding, and compares the answers; different answers for the two mean the server is a padding oracle. Nothing is decrypted.
- **`b.redos`** runs a regular expression against growing runs of text in a child process with its own time limit and flags one whose time blows up (catastrophic backtracking). Nothing is sent to any server.
- **`b.jsstatic`** reads a JavaScript file with regular expressions, never running it, for an embedded key, `eval`/`new Function`/`document.write`, a `postMessage` sent to any origin or a listener that does not check the sender, a source map, and plain-HTTP or internal-looking addresses.
- **`b.wasm`** parses a WebAssembly module's sections, never instantiating it, for host imports that touch files, processes or the network, a debug name section that leaks symbol names, and memory with no maximum size.
- **`b.oast`** sends a marker naming the pentester's own out-of-band listener (an interactsh-style server, a DNS logger) in common headers, a parameter and an XML body with an external entity, and says where each one went; it cannot see the listener itself, so an interaction has to be read there by hand. This is the only built-in tool meant to be read together with something outside Blindspot.

### The scoped client

`ScopedFetcher` (`app/tools/analyzers/scoped.py`) is the `Fetcher` a pentest gives its built-in tools. It asks the scope guard about every request and every redirect (followed here, one at a time, up to five, and only for `GET`; any other method gets the redirect itself back, since a browser would not replay a `POST` as a `GET`), reads a body only up to a limit, speaks HTTP/1.1 and HTTP/2 (through `httpx2`), and keeps each exchange as raw text for evidence. The guard looks a name up and the library looks it up again to connect, so a name that changes its answer in between is a gap the scope lists and the guard's refusal of loopback, link-local and metadata addresses close.

A tool that must send a method other than `GET`, or a body, asks for a `Requester` (`app.tools.analyzers.common.requester`); one that must write raw bytes on a connection of its own (a WebSocket handshake, a smuggling probe) asks for a `Wire` (`app.tools.analyzers.common.wire`). Both raise a plain `FetchError` for a fetcher that cannot, which a test exercises with a GET-only stand-in. `ScopedFetcher.exchange` opens the connection itself (the scope guard decides first, as for any other request) and reads until the peer closes, a byte limit is reached, or a wait elapses; the caller sees which of those happened.

The runner calls `HANDLERS[manifest.handler](values, fetcher)`.

## The Tools page: where a tool runs, and its limits

**Tools** in the menu (under System) lists every tool with its risk class, where it runs now, what is wrong if it cannot run, the program or image, and the limits it runs under. The tools are grouped into the categories of the OWASP WSTG, in its order: information gathering, configuration and deployment, identity management, authentication, authorization, session management, injection, error handling, cryptography, business logic, client side, API testing and WebAssembly. Then come vulnerability scanners that cover many of those, source code analysis and other (a custom tool that names no category). A category with no tool is not shown. Everyone signed in can read it; only an administrator can change anything.

When no Docker answers, a **Connect Docker** card above the list gives the steps to connect one, with a **Check again** button.

### The default and each tool's own choice

The default for every tool is one of four settings:

| Setting           | What it does                                                                                      |
| ----------------- | ------------------------------------------------------------------------------------------------- |
| **Auto**          | Local for tools that come with Blindspot (built in, core, or with no image), Docker for the rest. |
| **Prefer Local**  | Local, and Docker when Local cannot run.                                                          |
| **Prefer Docker** | Docker, and Local when Docker cannot run.                                                         |
| **Docker only**   | Docker, and nothing else.                                                                         |

A tool can have its own choice (**Follow the default**, **Local** or **Docker**). **An own choice is never switched silently**: a tool set to Docker while Docker is not connected is stopped with the reason (`Docker not reachable`), not run Local. The page then says "It would run Local. Choose that in its settings if you want it." Only the two `Prefer` defaults fall back, and then the tool is shown as running "the other way, as the default allows". A built-in tool runs inside the app and has no mode.

Per tool an administrator can also set: whether the tool may be used at all (a tool switched off is refused by the authorization check whatever else is true), a **program path** (Local; under `/usr`, `/bin`, `/sbin` or `/opt`; no shell, no interpreter, no `..`), an **image with its digest** (Docker; a reference ending in `@sha256:` and 64 hex characters, which [lets Blindspot pull and run it](docker.md#which-images-may-run); empty means Blindspot's own image for a tool that ships in it), the **timeout**, the **output cap**, **requests per second** for each target, **CPUs** and **memory** (Docker), and the **most the tool may do**. That last one can lower a tool's risk class (a tool whose manifest says `intrusive` can be held to `passive`) and never raise it. Empty fields are what the manifest says; **Reset** removes everything set for the tool.

### Test

**Test** runs the tool's version check (the arguments of its manifest, as a list, never through a shell, 10 seconds, a fixed environment, output cut at 4,000 characters) and shows the command, how it ended, how long it took, the version found and what was printed. It is offered where the tool runs Local. A tool set to Docker is not tested from here yet: its image is pulled, if Docker lacks it, the first time the tool runs, or before that with **Download image** ([Docker](docker.md)).

### When a tool cannot run

A tool whose program is not found, or whose Docker is not reachable or has no image, shows a **How to get it working** box under its facts. It lists what to do, in order, with the commands to run and a **Copy** button on each:

- **Program not found**: install commands for Debian and Ubuntu (`apt-get`), Alpine and Wolfi (`apk`) and macOS (`brew`) with the program's name, a link to the tool's own page when its manifest has a `homepage`, `command -v <program>` to find a copy that is installed somewhere else (then set that path in the tool's Settings), and, when the tool has an image, `docker pull <image>` to run it in Docker instead.
- **Docker not reachable**: a link to Docker's install guide, `docker version` to check that it answers, and the program alternative.
- **No image**: set an image with its digest in the tool's Settings, and download it with `docker pull`.

Blindspot never installs a program into itself or on the machine: the commands are for a person to copy and run. The one thing it fetches is a tool's pinned image, through the connected Docker, when an administrator presses **Download image**. The names in a command come from the validated manifest or setting and are shell-quoted. The steps are in `install` on each tool of `GET /api/tools/settings` (`title`, `detail`, `commands` of `label` and `text`, and `link`), and the list is empty for a tool that can run or is switched off.

### The API for settings

| Route                                 | Who   | What it does                                                                                             |
| ------------------------------------- | ----- | -------------------------------------------------------------------------------------------------------- |
| `GET /api/tools/settings`             | any   | The default, whether Docker is reachable, and every tool with its settings, limits and where it runs now |
| `PUT /api/tools/settings/default`     | admin | `{"mode": "auto" \| "prefer_local" \| "prefer_docker" \| "docker_only"}`                                 |
| `PUT /api/tools/settings/{id}`        | admin | Replace the settings of one tool (an empty field is the manifest's)                                      |
| `DELETE /api/tools/settings/{id}`     | admin | Back to the defaults                                                                                     |
| `POST /api/tools/settings/{id}/test`  | admin | Run the version check                                                                                    |
| `GET /api/tools/settings/images`      | any   | Each tool with a pinned image: whether Docker has it, and how far a download has got                     |
| `POST /api/tools/settings/{id}/image` | admin | Start downloading the tool's pinned image                                                                |

Changes are audited (`tool.settings.default`, `tool.settings.update`, `tool.settings.reset`, `tool.settings.test`, `tool.image.download`). Errors: `tool_not_found` (404), `no_pinned_image` and `docker_not_connected` (409), `builtin_tool` and `risk_above_manifest` (422), `cannot_test` (422, with what is wrong) and `no_version_check` (409). Removing a custom tool removes its settings.

Not yet: MCP servers, an editor for custom tools, default arguments and wordlists, installing and updating programs for you (the page only shows how, apart from downloading pinned images), and a network setting for tools.

## The scope guard and the permission policy

Two checks stand between an agent and a tool. Both are plain code, and nothing a model writes can change them: a model picks a tool and gives values; the risk class comes from the manifest, the agent's role from the runtime and the rules from administrators.

`authorize(session, pentest, role, tool, call)` in `app/tools/authorize.py` is the one question the runner asks before it starts a tool. It answers with a `Verdict` (`auto`, `ask` or `deny`) and a reason in plain words, kept with the run. A call is denied when:

- it is for a different tool than the one that was checked;
- the kill switch is on, the pentest is paused, or it is not authorized or running;
- a rule denies it, or the tool is destructive (those are off and no rule can turn them on);
- a target is out of scope, cannot be looked up, or is an address that is never reachable;
- the tool is active or riskier and names no target, so it cannot be held to a scope.

### The scope guard

`app/tools/guard.py` reads every `target` value of a call as a web address, a host (with or without a port), an address or a range. A name is looked up, and every address it has must be allowed by `CompiledScope.allows`, so a name that points at one public and one private address is refused. Loopback (the app's own container), cloud metadata addresses and the other addresses that are never reachable are refused whatever the scope says. `check_url` is for the runner to ask again about every redirect a response sends.

A tool that scans a host or a range does more than a web request, so it needs the whole host or range in scope: every port and both web schemes, with no path limit. A scope line of `https://app.example.com/shop` allows requests to that address and not a port scan of the host; the refusal says so. A range is checked as a whole: it must sit inside one scope line, may not overlap anything out of scope, and may not hold an address that is never reachable.

### The permission policy

With no rule: passive tools run on their own, active tools ask a person, intrusive tools always ask and destructive tools are off. A rule (a grant) is for an agent role (or any), a tool (or any), up to a risk class, and for one pentest (or all). It can make a tool run on its own, ask first or be denied. It can never skip the ask for an intrusive tool or turn a destructive tool on. A deny rule beats every allow rule; among allow rules the most specific wins (a tool beats a role, which beats every pentest). The kill switch beats all of it.

| Route                                  | Who   | What it does                                                          |
| -------------------------------------- | ----- | --------------------------------------------------------------------- |
| `GET /api/tools/policy`                | any   | The kill switch, the defaults and every rule                          |
| `PUT /api/tools/policy/grants`         | admin | Make a rule, or change the one for the same role, tool and pentest    |
| `DELETE /api/tools/policy/grants/{id}` | admin | Remove a rule                                                         |
| `PUT /api/tools/policy/kill-switch`    | admin | `{"on": true}` stops every tool at once, `{"on": false}` lets them go |

Pausing a pentest is its status (`running` to `paused`): a paused pentest runs no tools. Every change is in the audit trail (`tool.policy.grant`, `tool.policy.revoke`, `tool.policy.kill_switch`, with how many running tools it stopped). Turning the kill switch on also kills the tools that are running now, each with everything it started; see [Mission control](mission-control.md#the-kill-switch). Errors: `grant_destructive` and `grant_needs_a_person` (422), `tool_not_found`, `pentest_not_found` and `grant_not_found` (404), `too_many_grants` (409).

## The local runner

A `Runner` takes a `RunRequest` (the argument list the manifest built, its limits, a few environment variables, and input) and returns a `RunResult`. `LocalRunner` runs the program inside the container; the Docker runner (BLI-24) has the same shape, so nothing above it cares which one it is. A result holds the exact arguments, the program that was found, the exit code or the signal that ended it, whether it timed out or its output was cut, how long it took and the **raw output, verbatim**, standard output and error apart (`backend/app/tools/runner`). It is the record the audit trail and the results store keep.

### What it guarantees

- **Never a shell.** A program is started from an argument list. Quotes, `;`, `|`, `$(...)`, backticks, `*` and newlines in a value reach the program as plain text, and a request that names `sh`, `bash` and the other shells (even through a link under another name) is refused. Looking up the program uses a fixed search path, not the caller's.
- **Another user.** The API's own account cannot become anyone else, so the container runs a small service, the **launcher** (`python -m app.tools.runner.launcher`, s6 service `toolrunner`), as root with only the capabilities the container already keeps. It listens on `/run/blindspot-tools/launcher.sock`, answers only the API's account (the kernel says who is asking), checks every request again as if it came from anyone, holds it to its own ceilings, and starts the program through `setpriv` as `blindspot-tools`: an account that owns nothing, with no other group, **no capabilities** and **no-new-privileges**. The launcher refuses to start if that account is root.
- **A clean environment.** The program gets `PATH`, `HOME`, `TMPDIR` and `LANG`, and what the request names. It does not get the app's secret key, the DNS provider keys or anything else the container was started with. A request cannot set `PATH`, `LD_*`, `PYTHON*`, `BLINDSPOT_*` and the like.
- **Limits.** CPU time, memory, processes, file size and open files are the operating system's limits on the process (`RunLimits`), and the wall clock is the timeout. When the timeout passes, or the output goes over its cap, the program **and everything it started** (the whole process group) is killed, and so is anything it left running when it ended. The output is kept up to the cap, exactly as written, and the result says `truncated` or `timed_out`. At most 8 programs run at once.
- **A work directory.** Each run gets its own directory, owned by the tools user, as its working directory and `HOME`, and it is removed afterwards. It lives in `/run`, which is memory, so a run cannot fill the data volume.

### Where it is checked

The unit tests start real processes: shell characters, the timeout and the output cap (each checking that a child the program started is gone), the limits as the process sees them (`/proc/self/limits`), the environment, stopping and the launcher's checks on its socket, with `setpriv` replaced by a stand-in that records what it was told. The **container job** in CI then runs `python -m app.tools.runner.selftest` inside the built image, as the API's account, through the launcher: it has a program print its own `/proc/self/status` and checks that it ran as `blindspot-tools`, with empty capability sets, `NoNewPrivs` set and no groups; that its environment holds nothing it was not given; that it can write to its own folder; that it cannot read the app's secret key; and that a program that runs too long is stopped.

### What it cannot do

The container has no `NET_RAW`, so tools that need raw sockets (nmap's SYN scan, `-O`) fall back to what an unprivileged user can do, or say they cannot run. The Docker runner is for those. Outside the container there is no launcher: set `BLINDSPOT_TOOLS_SOCKET` to one, or the app has no runner and the missions API answers `no_runner`.

| Setting                       | Default                            | What it is                                                    |
| ----------------------------- | ---------------------------------- | ------------------------------------------------------------- |
| `BLINDSPOT_TOOLS_SOCKET`      | the launcher's socket in the image | Where the API finds the launcher; empty means no local runner |
| `BLINDSPOT_TOOLS_USER`        | `blindspot-tools`                  | The account programs run as (launcher)                        |
| `BLINDSPOT_TOOLS_CLIENT_USER` | `blindspot`                        | The only account the launcher answers (launcher)              |
| `BLINDSPOT_TOOLS_WORK`        | `/run/blindspot-work`              | Where each run's directory is made (launcher)                 |

## The API

| Route                           | Who   | What it does                                                       |
| ------------------------------- | ----- | ------------------------------------------------------------------ |
| `GET /api/tools`                | any   | Every tool: id, name, tier, origin, risk, capabilities, `explain`  |
| `GET /api/tools/{id}`           | any   | One tool with its whole manifest, fingerprint and target parameter |
| `POST /api/tools/{id}/preview`  | admin | `{"values": {...}}` → the exact `argv` and `targets`; runs nothing |
| `POST /api/tools/custom`        | admin | Define a custom tool (the body is the manifest, `tier` is ignored) |
| `PUT /api/tools/custom/{id}`    | admin | Replace a custom tool's definition (its id cannot change)          |
| `DELETE /api/tools/custom/{id}` | admin | Remove a custom tool                                               |

Errors use the usual problem format: `invalid_tool` (422, with what is wrong), `invalid_tool_input` (422), `tool_not_found` (404), `tool_exists` and `too_many_tools` (409).
