# Administrator guide

Installing Blindspot and looking after it. Running pentests is in the [user guide](user-guide.md).

## Install

```sh
git clone https://github.com/brianbaggs35/blindspot.git
cd blindspot
cp .env.example .env      # optional: ports, host names, DNS keys for Let's Encrypt
docker compose up -d
docker compose logs blindspot | grep "setup code"
```

Open `https://localhost` (or the port you set), enter the setup code, make the first administrator and choose how HTTPS should work. See [Running the container](how-to/container.md) and [the setup wizard](how-to/setup.md).

The image is several GB, because the security tools are in it.

## HTTPS certificate

To get or renew a Let's Encrypt certificate at any time, open **Status** and choose **Open HTTPS certificate**. See [The certificate page](how-to/setup.md#after-setup-the-certificate-page).

## Set up AI providers

Add Anthropic, OpenAI or Ollama under **AI providers**, fetch the models, choose a model for each role and set budgets. See [AI providers and spend](how-to/ai-providers.md). Prompts, caps and tool lists can be narrowed in [Agent Studio](how-to/agent-studio.md).

## Tools

The **Tools** page shows every tool, where it runs, what stops it and the limits it runs under. Most run inside Blindspot with nothing to install. Connect Docker for stronger isolation and to run ZAP and Nikto from their official images. See [Tools](how-to/tools.md), [Docker](how-to/docker.md) and the [tool reference](reference/tools.md). Connecting Docker gives whoever controls Blindspot control of Docker on that machine; read [the socket proxy option](how-to/docker.md#connecting-docker) first.

## People

**Users** adds accounts and gives each a role: administrator or viewer. Everyone can add passkeys in their account. Passkeys belong to the server's name, so set `BLINDSPOT_HOSTNAMES` before people add them, and note that changing it later makes them unusable. Five wrong passwords lock an account for 15 minutes. Every sign-in and change is in the **Audit log**. See [Accounts and sign-in](how-to/accounts.md).

## Secrets

Stored credentials, password hashes and API keys are sealed with one key. By default it is made on first start and kept in the data volume. To keep it apart from backups, set `BLINDSPOT_SECRET_KEY` or `BLINDSPOT_SECRET_KEY_FILE` before the first start. **Losing the key loses every password and stored secret.** See [Secrets](how-to/secrets.md).

## Back up

Everything is in the `data` volume ([what is stored where](how-to/container.md#what-is-stored-where)). Stop Blindspot so the database is at rest, archive the volume and start it again. Run this next to `compose.yaml`:

```sh
docker compose stop
mkdir -p backup
docker compose run --rm --no-deps -v "$PWD/backup:/backup" --entrypoint tar blindspot \
  czf /backup/blindspot-data.tar.gz -C /data --exclude=tool-cache .
docker compose start
```

`tool-cache` is left out: it holds databases the scanners download again. Unless you supply the secret key yourself, the archive holds both the data and the key to it, so keep it as safe as the server. Back up `.env` and `certs/` too if you use them.

## Restore

On a new or emptied installation, with the same `compose.yaml` and `.env`. The first command **deletes the current data**:

```sh
docker compose down -v
docker compose run --rm --no-deps -v "$PWD/backup:/backup:ro" --entrypoint tar blindspot \
  xzpf /backup/blindspot-data.tar.gz -C /data
docker compose up -d
```

## Upgrade

Read the [changelog](../CHANGELOG.md), back up, then:

```sh
docker compose pull
docker compose up -d
```

The database is migrated at start. Before a migration changes it, a copy is written to `/data/backups` ([the database](how-to/database.md#migrations-in-the-container-and-the-backup-before-them)), and if either step fails the API does not start. To go back to an older version, restore a backup taken with that version and set its tag on the `image:` line of `compose.yaml`.

Methodology updates are separate: they are offered on the **Methodologies** page and applied after you review them ([Methodologies](how-to/methodologies.md)).

## When something is wrong

The [status page](how-to/status.md) says whether each part works. `docker compose logs blindspot` has the detail.
