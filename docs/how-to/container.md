# Running Blindspot in a container

Blindspot is one container: nginx (TLS), the API and PostgreSQL 19, supervised by s6. The database has no TCP port and no password; the API talks to it over a unix socket and PostgreSQL checks who is asking with the kernel (peer authentication).

## Start it

```sh
docker compose up -d
```

Then open <https://localhost>. The first start makes a self-signed certificate, so the browser warns once.

From a checkout of the repository, `make` does the same and more:

| Command       | What it does                                                                                                                                                                                                                                         |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `make up`     | Builds the image from the checkout and starts Blindspot, then waits until it is healthy. Run it again after the code changes to rebuild and restart the new version; the data is kept                                                                |
| `make down`   | Stops Blindspot and removes its container. Volumes and images are kept, so `make up` brings it back with **all** its data                                                                                                                            |
| `make delete` | Stops Blindspot and deletes everything: the container, the data volume (accounts, pentests, the secret key), the images, the scan cache and the Docker build cache. It asks you to type `delete` first; `make delete CONFIRM=yes` skips the question |

`make delete` also clears the build cache of the whole machine, not only this project's, and it cannot be undone.

| Setting                     | Default | What it does                                                                                                                                                                                                         |
| --------------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `BLINDSPOT_HTTPS_PORT`      | `443`   | The port https is published on. `http://` on `BLINDSPOT_HTTP_PORT` (`80`) redirects to it                                                                                                                            |
| `BLINDSPOT_HOSTNAMES`       | none    | Comma-separated names and addresses the self-signed certificate is valid for (besides `localhost`). The first one is also the name passkeys belong to, so changing it invalidates them (see [Accounts](accounts.md)) |
| `BLINDSPOT_HSTS`            | `0`     | `1` sends `Strict-Transport-Security`. It covers the whole host name and lasts a year, so it is opt-in                                                                                                               |
| `BLINDSPOT_SECRET_KEY`      | none    | The key that seals stored credentials (32 characters or more). Empty: one is made on first start in `/data/secrets`. See [Secrets](secrets.md)                                                                       |
| `BLINDSPOT_SECRET_KEY_FILE` | none    | The same key, read from a file (a Docker secret), instead of the variable                                                                                                                                            |
| `BLINDSPOT_SETUP_CODE`      | none    | The first-run setup code, 16 to 64 characters, instead of one made and printed at start. For unattended installs and tests; see [Accounts](accounts.md)                                                              |

Set them in the shell or in a `.env` file next to `compose.yaml`. Copy `.env.example` to `.env` to start from the commented list.

### Using other ports

When 443 or 80 is taken, for example on a machine with several containers, put the ports you want in `.env`:

```
BLINDSPOT_HTTPS_PORT=8443
BLINDSPOT_HTTP_PORT=8080
```

Then run `make up` (or `docker compose up -d`) and open `https://localhost:8443`. `make up` prints the address with the port from `.env`. A port set in the shell wins over `.env`. Plain `http://` on the HTTP port redirects to the https port, and the setup wizard shows the address with the port once the certificate is installed.

## Versions

The image runs **Python 3.15.3**, **nginx 1.31.11** (mainline) and **PostgreSQL 19.0**, the latest patch releases when they were chosen. The Dockerfile asks for them as minimums (`ARG PYTHON_VERSION`, `NGINX_VERSION` and `POSTGRES_VERSION`), and `apk` refuses to install anything older, so a base image that falls behind fails the build instead of shipping an old version. The smoke test then asks the running container for its versions, and CI uses the same Python and PostgreSQL (`.github/scripts/check-runtime-versions.sh` fails when they differ). To move to newer versions, change the three ARGs, the `python-version` and `postgres` image in the workflows, and the numbers in this guide, in one pull request.

## Certificates

- **Self-signed (default):** made at the first start, valid for a year, made again when it has less than 30 days left. It lives in the `data` volume.
- **Let's Encrypt (recommended):** the [setup wizard](setup.md) can get a free certificate for your host name through your DNS provider's API and install it. It is renewed automatically when 30 days are left. A restart keeps using it. Later, administrators can issue, replace and renew it on the [certificate page](setup.md#after-setup-the-certificate-page).
- **Your own:** put `fullchain.pem` and `privkey.pem` in [`./certs`](../../certs/README.md). See below.
- An expired certificate makes the container unhealthy.

### Your own certificate

Put the certificate (with its intermediates) in `certs/fullchain.pem` and its key in `certs/privkey.pem`, next to `compose.yaml`. These are the names Let's Encrypt uses, and `compose.yaml` already mounts the folder. Other files in it are ignored, so you can copy a whole Let's Encrypt folder:

```sh
sudo cp -L /etc/letsencrypt/live/blindspot.example.com/*.pem certs/
```

`-L` matters: the files in `/etc/letsencrypt/live` are links, and a link leads nowhere inside the container.

A running container looks in the folder every 15 seconds and reloads nginx when the pair is new or has changed, so there is nothing to restart. To have certbot do the copy after each renewal, put the command in a deploy hook, such as `/etc/letsencrypt/renewal-hooks/deploy/blindspot.sh`:

```sh
#!/bin/sh
cp -L "$RENEWED_LINEAGE/fullchain.pem" "$RENEWED_LINEAGE/privkey.pem" /path/to/blindspot/certs/
```

Without compose, mount the folder yourself: `-v /path/to/certs:/certs:ro`.

- Your certificate always wins over the one from the setup wizard and the self-signed one.
- A pair that does not fit (a missing file, a key of another certificate, a key with a passphrase) is not used, and `docker compose logs blindspot` says why. What was being served stays; at a start, the wizard's or the self-signed certificate is used.
- An expired certificate of yours is still used, and the log says that it has expired.
- Take the files out to go back. The wizard's certificate takes over at once if there is one, else restart the container.
- The private key is in that folder in the clear, so keep the folder readable by you only. Git ignores everything in it except its README.

## What is stored where

| Path    | What                                                                                                                                                                                       |
| ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `/data` | The `data` volume: the database, certificates, the generated secret key, evidence, reports, backups, and in `tool-cache` the vulnerability databases Trivy and Grype download (several GB) |
| `/run`  | A tmpfs: sockets, the copy of the certificate nginx uses, s6's state                                                                                                                       |
| `/tmp`  | A tmpfs                                                                                                                                                                                    |

Everything else in the container is read-only. Back up the `data` volume.

## How it is locked down

- **Read-only file system**, `no-new-privileges`, a process limit, and every capability dropped except `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `SETUID`, `SETGID` and `KILL`. `KILL` is there because the root supervisor must be able to stop the API and PostgreSQL, which run as other users. Without it the signal is refused, and the container cannot stop cleanly.
- **Little runs as root.** The entrypoint, s6 and nginx's master process (which opens the logs and reads the key, as nginx always does) are root. The API runs as `blindspot`, PostgreSQL as `postgres`, started with `setpriv`, and nginx's workers, the processes that handle requests, as `nginx`. Security tools run as `blindspot-tools`, started by a small root service (the launcher) that only the API can ask, with no capabilities ([The local runner](tools.md#the-local-runner)). This is why Trivy's "image runs as root" finding is ignored in `.trivyignore.yaml`, with this reason and an expiry date.
- **Ports above 1024 inside** (8443 and 8080), so binding them needs no capability. Compose publishes them as 443 and 80.
- **Only nginx listens on TCP.** The API listens on `/run/blindspot/api.sock` (readable by nginx only) and PostgreSQL on `/run/postgresql` (readable by the API only). The smoke test in CI fails if anything else listens.
- **TLS 1.3 only**, no session tickets, no server version, and a Content-Security-Policy without inline scripts or `eval`. Styles are allowed by a per-request nonce that nginx puts in the page; inline style _attributes_ are allowed because Vuetify sets them (they cannot run script).

## Building

```sh
docker build --target runtime -t blindspot .
.github/scripts/run-container.sh blindspot blindspot-local 8443   # the hardened flags compose uses
.github/scripts/smoke-test.sh blindspot-local 8443
```

The image is built on Chainguard's Wolfi and upgrades every package at build time, so a rebuild picks up the day's fixes. Wolfi keeps only the newest version of each package, so packages are not version-pinned; the base image is pinned by its digest instead, and Dependabot's Docker updates keep that digest current.

### Why `sqlite-libs` is installed

Blindspot stores everything in PostgreSQL and never opens a SQLite file, but `apk add` still installs Wolfi's `sqlite-libs`. It is not something we ask for: it arrives as a dependency of two things the image needs. Wolfi's `python-3.15-base` depends on it (the standard library's `sqlite3` module links against it, and it is the Python that runs the API and the Python tools), and so does `cyrus-sasl-mit-libs`, which `libldap-2.6` needs, which `curl`, `acme.sh` and the PostgreSQL client pull in. Removing it would mean removing Python and curl, so it stays. It is a shared library only: nothing in the image starts a SQLite database, and a Trivy finding in it is judged like any other package's.

## Restarts and upgrades

A newer major version of PostgreSQL cannot open the files of an older one, and the container does not convert them. A `data` volume made by Blindspot 0.0.5 or earlier (PostgreSQL 18) therefore does not start: the logs say the database files are incompatible with the server. Keep running the old version, or remove the volume with `make delete`, which deletes everything in it.

Every step of the entrypoint is safe to repeat. The database is created in a side directory and moved into place only when it is complete, so a crash during the first start leaves nothing half-made. The database is migrated at every start, before the API serves anything, and a copy of it is written to `/data/backups` first when the migration will change it (see [the database](database.md)). Migrations are idempotent too.
