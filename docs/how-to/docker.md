# Docker

A tool can run in a Docker container instead of directly in the Blindspot container (see [Tools](tools.md#where-tools-run)). This page covers how to connect Docker, which images may run, what a tool's container is allowed to be, and what happens when something goes wrong.

Docker is optional. With no Docker address set, tools set to **Local** keep running in the container, and tools set to **Docker** say that Docker is not connected instead of silently running somewhere else.

## Connecting Docker

Set `BLINDSPOT_DOCKER_HOST` to one of:

- `unix:///var/run/docker.sock`: the Docker socket, mounted into the Blindspot container.
- `tcp://socket-proxy:2375`: a restricted socket proxy, such as Tecnativa's `docker-socket-proxy`. This is the better choice: the proxy allows only the calls Blindspot needs.

Mounting the socket gives whoever controls the container control of the host. Blindspot never asks Docker for more than the allow-list below, and a socket proxy that enforces the same list means a bug in Blindspot cannot widen it. The address never goes through a proxy from the environment and redirects are never followed.

| Setting                         | Default                              | What it does                                  |
| ------------------------------- | ------------------------------------ | --------------------------------------------- |
| `BLINDSPOT_DOCKER_HOST`         | empty (Docker not connected)         | Where Docker is.                              |
| `BLINDSPOT_DOCKER_LOCK_FILE`    | `backend/app/tools/images.lock.json` | The images tools may run in, by digest.       |
| `BLINDSPOT_DOCKER_PULL_MISSING` | `true`                               | Pull an image the first time a tool needs it. |

## The image list

Every image is named by its digest, `registry/repository@sha256:...`, never by a tag that can move. `images.lock.json` ships with a release (the release pipeline writes it) and lists each image with its registry, repository and digest, and optionally its size, whether it comes from a third party, the checksum of a `docker save` archive (kept for importing an image without a network, which the Docker setup page will offer), and where its signature and SBOM are. A lock file that is malformed, names an unknown registry or uses a tag is refused with the entry and the reason. An image that is not in the list is never pulled or run.

After a pull, Blindspot asks Docker for the image it received and compares the digest. A mismatch is refused and the image is not used.

## What a tool's container may be

Each container is checked before it is created, and anything not on the list is refused:

- not privileged, no added capabilities (all dropped), `no-new-privileges`;
- runs as the unprivileged user `65532:65532`, with a read-only root file system and memory-backed `tmpfs` for its working folders;
- no host mounts, devices, volumes from other containers, host PID or IPC namespaces, or published ports;
- the network is `bridge` or `none`, never the host's or another container's;
- memory, process and CPU limits are always set.

The only calls Blindspot makes to Docker are: ping and version, inspect and pull an image, create, start, wait for, kill, read the logs of and remove a container. It never runs a command inside a running container, builds an image or reads anything else.

A run is killed when it reaches its time limit or its output cap, and its container is always removed. Input on stdin is not offered in Docker mode.

## Pulling images

Pulling streams its progress, so the page shows a percentage rather than a spinner. A failure is classified and said in words, with what to do about it: no network, the registry cannot be reached, rate limited, not signed in, no disk space, the digest does not match, the image is not found, or refused by the allow-list. Transient failures are retried with a growing, randomised delay; the others are not.

## Tool pack images

Most Docker-mode tools do not have their own image: they ship together in one of five pack images, grouped by what they are for and built from `docker/packs/*/Dockerfile`:

| Pack        | Tools                                                                               |
| ----------- | ----------------------------------------------------------------------------------- |
| `recon`     | subfinder, dnsx, httpx, katana, tlsx, naabu                                         |
| `web`       | ffuf, dalfox, testssl.sh, wafw00f, commix, SSTImap, retire, graphw00f, schemathesis |
| `osint`     | theHarvester                                                                        |
| `ysoserial` | ysoserial                                                                           |
| `checkov`   | Checkov                                                                             |

Each pack is a multi-stage build on the same digest-pinned Wolfi base as the app image, with every upstream tool pinned to an exact version or tag; it runs as `65532:65532` with `HOME=/tmp`, under the same container rules as any other Docker-mode tool above, so a pack adds no capability the tool runner does not already grant (naabu's SYN scan needs `CAP_NET_RAW`, which the runner never grants, so only its connect-scan mode works here).

A pull request that touches `docker/packs/**` builds, Trivy-scans and smoke-tests every pack on `amd64` in CI (`.github/workflows/ci.yml`, the `tool-packs` job; a smoke test runs each tool and fails only if it printed nothing at all, not on its exit code, since several of these print a version and still exit non-zero for an unrecognised flag). Once that change reaches master, `.github/workflows/pack-release.yml` builds each pack for both `amd64` and `arm64` on a runner of its own CPU, scans and smoke-tests it again, pushes it to `ghcr.io` by digest, joins the two into one multi-platform image tagged `latest`, and signs it with the same GitHub-native, Sigstore-based build attestation the main image's own release pipeline uses (`release.yml`). It then opens a pull request that records the digest it just published in `images.lock.json`, since only that workflow run knows the digest is real.
