# The status page

**Status**, in the menu, says how each part of the installation is doing. Anyone signed in can read it. It asks again every 15 seconds while it is on screen, and **Check again** asks at once.

Each part is **Working**, **Needs attention**, **Not working** or **Off** (nobody switched it on):

| Part              | What it looks at                                                           |
| ----------------- | -------------------------------------------------------------------------- |
| API server        | The release, the environment and how long it has been up                   |
| Database          | PostgreSQL's version and size, and whether every migration has run         |
| Data storage      | How full the disk with the data folder is (attention from 90%)             |
| Agents            | Whether this server can run pentests, missions going and approvals waiting |
| AI providers      | Providers and models that are switched on                                  |
| Tool launcher     | Whether the service that starts tools inside the container answers         |
| Docker            | Whether Docker answers, when it is connected                               |
| Tools             | How many tools can run, cannot run, or are switched off                    |
| CVE data          | When the CISA KEV and EPSS lists were last downloaded, and any failure     |
| HTTPS certificate | The certificate installed from Blindspot, and when it ends (from 14 days)  |

On the _HTTPS certificate_ card, administrators have a link to the [certificate page](setup.md#after-setup-the-certificate-page).

Below them are the versions that are running: Blindspot, Python, PostgreSQL and the libraries the agents and tools use. The same information is at `GET /api/status`.
