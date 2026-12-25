# CVE enrichment

Blindspot links findings to **CVEs** and says how serious each one is: its CVSS score, whether it is known to be exploited right now (CISA KEV), and how likely it is to be (EPSS). The data comes from public services and is kept in the database, so a finding still shows its CVEs when the network is off, marked as old. The **CVE data** page (System, in the menu) shows where the data stands; a finding's page shows its CVEs.

## Where the data comes from

| Service                                    | What it gives                                                                 | How often it is asked                                                       |
| ------------------------------------------ | ----------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| NVD (NIST), API 2.0                        | The description, the CVSS score and vector, the affected products (CPE names) | A CVE once a day, the first time it is needed                               |
| CIRCL Vulnerability-Lookup                 | The same record as CVE JSON 5, used when NVD cannot answer                    | Only when NVD fails or does not know the CVE                                |
| CISA Known Exploited Vulnerabilities (KEV) | Which CVEs are known to be exploited, since when, and what to do              | One file, downloaded once a day                                             |
| FIRST EPSS                                 | The chance that a CVE is exploited in the next 30 days (and its percentile)   | The API for the CVEs on screen; one daily file for the ones the app follows |
| OSV                                        | The CVEs of a package (Maven, npm, PyPI and so on) at a version               | When a product is looked up with an ecosystem                               |

EPSS sends its numbers as text; they are read as numbers and checked to be between 0 and 1. Everything a service sends is treated as untrusted: each field is checked for its type and size, a score outside its range is dropped, a description is cut to 4,000 characters, and what is not understood is left out rather than guessed. A CVE id is only ever accepted in the form `CVE-YYYY-NNNN`.

## Being a good guest

Every service is asked politely, and the same way:

- A **timeout** on every call (15 seconds), and answers over 64 MiB are refused.
- A **rate limit** per service, as a sliding window, as the service states it: NVD allows 5 calls in 30 seconds (50 with an API key), and the others are asked at a gentler pace. A call that would have to wait more than 10 seconds for its turn is refused instead of held; a shorter wait is waited out.
- Up to three **retries** for a busy or failing service (408, 429 and 5xx, or no answer), waiting 0.5, 1 and 2 seconds with a little random jitter, or as long as the service's own `Retry-After` says (never more than 30 seconds). A refusal such as 403 is not retried.
- A **circuit breaker**: after five failed calls in a row a service is paused for five minutes, and the CVE data page says so. The first call after the pause decides whether it opens again.

## The cache

- **A CVE record** (description, CVSS, affected products) is kept for 24 hours. A lookup inside that time costs no request. After that the next lookup asks again.
- **KEV and EPSS** are downloaded once a day in bulk, in the background, and an administrator can download them now. The download sends the `ETag` and `Last-Modified` the service gave last time, so a day with no change costs one small request that answers 304. EPSS answers for its current file with a redirect to the file of the day, which is followed; only a redirect to the same host over HTTPS ever is. The EPSS file has about 240,000 rows; only the CVEs the app follows (a cached record, a KEV entry, a finding's CVE) are kept.
- A list **older than 36 hours** is out of date. The CVE data page says so, and so does every CVE that uses it.
- **Offline.** When a service cannot be reached the kept answer is shown, with an **Out of date** mark and a note that says how old it is ("The description and CVSS score are from 3 days ago."). A CVE that was never fetched shows as unknown with the reason ("NVD did not answer.") instead of an error. Nothing fails because a public service is down.
- Only a few unknown CVEs (five) are asked for at a time; the rest say so and are fetched the next time.

The daily download starts two minutes after the server starts and then repeats every `BLINDSPOT_CVE_REFRESH_HOURS` hours (default 24; 0 turns the background download off, and the **Download now** button still works). A download that fails is logged and tried again at the next time; the data already kept is not touched.

## On a finding

A finding has a **Known vulnerabilities** section. Each CVE shows its id (a link to the whole NVD record), its CVSS score with the severity in words, **Exploited in the wild** when it is on the KEV list, its EPSS share, what it is, and the vector. An administrator can:

- **Set the CVEs**: type the ids (spaces, commas or lines; letters in any case). An id that is not a CVE id is named and nothing is saved until it is fixed. A finding keeps at most 50 CVEs.
- **Find by product and version**: enter a product (or package) and a version, and optionally a vendor and a package ecosystem. NVD is asked for the CVEs whose affected products (CPE) match, and OSV too when an ecosystem is given. The results come with the most worrying first (known exploited, then likely to be exploited, then by CVSS), and each has a button to add it to the finding.

Changing a finding's CVEs is on its timeline ("Changed the CVEs, added CVE-2021-44228") and in the audit log as `finding.cves`. Saving the same set again changes nothing and writes nothing.

## The CVE data page

It shows each downloaded list (when it was downloaded, how many entries, the last error if the download failed), each service (available, or paused after failures), and whether an NVD API key is set. Everyone signed in can read it and look up a CVE by id or a product by version. An administrator can **Download now** and set the **NVD key**.

The NVD key is optional. It raises NVD's limit from 5 to 50 calls in 30 seconds. It is stored sealed in the database (with the app's other secrets), is never sent back (the page only shows its last four characters), and is never written to a log or the audit trail (which only records that it was set or removed). Request one free on the NVD site.

## The API

All routes need a signed-in account; the ones that change something need an administrator.

| Route                                        | Does                                                                                                 |
| -------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `GET /api/cve/{cve_id}`                      | One CVE with `cvss`, `kev`, `epss`, `stale` and `notes`; `known: false` when no service describes it |
| `POST /api/cve/match`                        | `{product, version, vendor?, ecosystem?}`: the CVEs of a product and version, most worrying first    |
| `GET /api/cve/status`                        | The downloaded lists, the services (`paused`), and whether a key is set (`nvd_key`, `nvd_key_last4`) |
| `POST /api/cve/refresh`                      | Download KEV and EPSS now (administrator; audit `cve.refresh`)                                       |
| `PUT /api/cve/settings`                      | `{nvd_api_key}` (8 to 100 letters, digits and dashes, or `null` to remove); audit `cve.settings`     |
| `GET /api/pentests/{id}/findings/{fid}/cves` | A finding's CVEs, each as above                                                                      |
| `PUT /api/pentests/{id}/findings/{fid}/cves` | `{ids: [...]}` replaces a finding's CVEs (administrator; not in the trash, not archived)             |

A product lookup needs at least one service to answer: when none does it is `503 cve_sources_unreachable`.

## Testing

The tests never reach the network. The responses of the five services are recorded in `backend/tests/fixtures/cve` (trimmed from the real answers for Log4Shell), and a fake network serves them through the HTTP client's mock transport. The clock is a test's own, so "three days later, offline" is a test that takes no time.
