# Setup wizard and HTTPS

The first time you open Blindspot, a wizard sets everything up. It runs **once**: when the first administrator is created the server closes every setup route for good (they answer `404`), the setup code stops working, and anyone who opens `/setup` is sent to sign in.

## The steps

1. **Setup code.** The code printed in the container's log (`docker logs blindspot`, look for `setup_required`), or the one you chose with `BLINDSPOT_SETUP_CODE`. A wrong code is counted like a failed sign-in and throttled.
2. **Your account.** Name, username, email and password (the password rules are shown as you type). The email is the address Let's Encrypt writes to about your certificate.
3. **HTTPS.** Keep the self-signed certificate Blindspot made (browsers warn once), or get a free Let's Encrypt certificate (below).
4. **Finish.** Review, then **Create the administrator**. Nothing is created before this button, so leaving half way changes nothing.

If you chose Let's Encrypt, the real certificate is requested right after the account exists, with a progress bar. When it is installed the page shows the address to use from then on.

## A Let's Encrypt certificate

Let's Encrypt must be shown that you control the host name. The wizard does it with the **DNS-01 challenge**: it adds a temporary `_acme-challenge` TXT record to your domain through your DNS provider's API, Let's Encrypt looks it up, and the record is removed. The server does not have to be reachable from the internet, and no port 80 or 443 is needed. The work is done by [acme.sh](https://github.com/acmesh-official/acme.sh), which is part of the image, using its DNS plugins.

### Put the keys in `.env`

Keys are **never typed into the page, and never shown**. Copy `.env.example` to `.env` next to `compose.yaml` and fill in the variables of one provider, then start (or restart) Blindspot: `docker compose up -d`. `compose.yaml` passes the file to the container.

| Provider        | Variables (required unless noted)                                                            | Where to make the key                                  |
| --------------- | -------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| IONOS           | `IONOS_PREFIX`, `IONOS_SECRET`                                                               | IONOS Developer Console, DNS API key                   |
| Cloudflare      | `CF_Token` (a token with Zone:DNS:Edit); `CF_Account_ID`, `CF_Zone_ID` only for a zone token | Cloudflare dashboard, My Profile, API Tokens           |
| Amazon Route 53 | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`                                                 | AWS IAM, a user that may change Route 53 records       |
| DigitalOcean    | `DO_API_KEY`                                                                                 | API, Tokens                                            |
| Hetzner         | `HETZNER_TOKEN`                                                                              | Hetzner Console, Security, API tokens                  |
| GoDaddy         | `GD_Key`, `GD_Secret`                                                                        | GoDaddy Developer Portal                               |
| Namecheap       | `NAMECHEAP_USERNAME`, `NAMECHEAP_API_KEY`, `NAMECHEAP_SOURCEIP`                              | Profile, Tools, API access (allow the address you set) |
| OVH             | `OVH_END_POINT` (for example `ovh-eu`), `OVH_AK`, `OVH_AS`, `OVH_CK`                         | OVH API, create a script application                   |
| Gandi           | `GANDI_LIVEDNS_TOKEN`                                                                        | Organizations, Personal access tokens                  |
| Porkbun         | `PORKBUN_API_KEY`, `PORKBUN_SECRET_API_KEY`                                                  | Account, API access (and switch it on for the domain)  |
| deSEC           | `DEDYN_TOKEN`                                                                                | Token Management                                       |
| Linode (Akamai) | `LINODE_V4_API_KEY`                                                                          | Cloud Manager, API Tokens                              |
| Vultr           | `VULTR_API_KEY`                                                                              | Account, API                                           |

The names are the ones acme.sh's DNS plugins read, so its documentation applies. The wizard shows which of a provider's variables the container has (found or not set) and never their values. If a restart is needed to add them, read the new setup code from the log again, unless you set `BLINDSPOT_SETUP_CODE`.

### Test, then request

Before anything is created, **Test the keys with Let's Encrypt** runs the whole challenge against Let's Encrypt's _staging_ service: it adds and removes the DNS record and proves the keys work, installs nothing and uses none of the real rate limits. A progress bar and a list of steps show what is happening (and what acme.sh printed, with every key scrubbed). Continue is only possible after a test passes, if you chose Let's Encrypt.

After the account is created the same job runs against the real service and installs the certificate. If it fails you can try again or carry on with the self-signed certificate; an administrator can start it again later on the certificate page (below).

### How it is installed and renewed

- The API (an unprivileged user) writes `fullchain.pem` and `privkey.pem` to `/data/certs/acme/` only after checking that the certificate names your host and matches its key and has not expired.
- A small service in the container, `certsync`, runs as root, checks the pair again, copies it to where nginx reads it and reloads nginx, so no restart is needed. A certificate in `./certs` ([your own](container.md#your-own-certificate)) always wins.
- At start the container uses the installed certificate if it is valid.
- Twice a day the API checks the installed certificate and renews it when 30 days or less are left, with the same keys from the environment. Keep them in `.env`. The number of days can be changed, and renewing switched off, on the certificate page.
- acme.sh's own state (account key, a record of each certificate) is in `/data/acme`, separate for staging and production. It is part of the `data` volume.

### After setup: the certificate page

Administrators can get, replace and renew the certificate at any time. Open **Status** and, on the _HTTPS certificate_ card, choose **Open HTTPS certificate** (or go to `/certificate`). Nothing from the setup wizard is needed again, only the DNS provider's keys in `.env`; after adding them, run `docker compose up -d` and reload the page.

- **Current certificate:** the host name, DNS provider, email, dates and days left, with **Renew now**.
- **Issue a new certificate:** the host name, DNS provider and the email Let's Encrypt writes to. This goes straight to the real service, so a mistake counts towards Let's Encrypt's [rate limits](https://letsencrypt.org/docs/rate-limits/). The setup wizard's rehearsal is not part of this page.
- **Automatic renewal:** on or off, and how many days before the end it happens (1 to 60, 30 to start with). A certificate is never renewed by itself before a third of its lifetime has passed, so a large number cannot ask for a new one at every check.

A renewal that fails is tried again at the next check, and the page shows the last failed job until Blindspot restarts.

### What is and is not protected

The setup routes, before an administrator exists, answer only to the setup code. After it, `/api/setup/*` answers `404`. Certificates are managed by administrators only, and every request to get one is in the audit log. The keys are passed only to acme.sh, in its environment, and nothing else of the container's environment (the app secret key, the database address) reaches it.

## The API

| Route                             | Who           | What                                                                                      |
| --------------------------------- | ------------- | ----------------------------------------------------------------------------------------- |
| `POST /api/setup/check`           | setup code    | Whether the code is right; the providers (which variables are set), the host and the port |
| `POST /api/setup/tls/verify`      | setup code    | Start a test of the keys against the staging service; answers `202` with a job            |
| `POST /api/setup/tls/status`      | setup code    | `{setup_code, job_id}`: the job's progress, steps, log and error                          |
| `GET /api/certificates`           | administrator | The installed certificate, the renewal settings, the last job and what a new one can use  |
| `PUT /api/certificates/renewal`   | administrator | `{automatic, days_before}`: change how the certificate renews                             |
| `POST /api/certificates/renew`    | administrator | Renew the installed certificate now; answers `202` with a job                             |
| `POST /api/certificates/issue`    | administrator | `{host, provider, email?}`: get and install a certificate; answers `202` with a job       |
| `GET /api/certificates/jobs/{id}` | administrator | A job's progress                                                                          |

Only one certificate job runs at a time (`409 busy`). A job has `status` (`running`, `succeeded`, `failed`), `percent`, `steps` (each `waiting`, `running`, `done` or `failed`), the last 300 lines acme.sh printed (scrubbed) and an `error` in plain words.

## Settings

| Variable                         | Default   | What                                                                  |
| -------------------------------- | --------- | --------------------------------------------------------------------- |
| `BLINDSPOT_ACME_BIN`             | `acme.sh` | The ACME client to run (development and tests point it at a stand-in) |
| `BLINDSPOT_ACME_TIMEOUT_SECONDS` | `900`     | How long one run may take before it and its children are stopped      |
